from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, delete, null, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.common.clock import Clock, utc_now
from app.common.exceptions.base import InvalidDependencyStateError
from app.common.idempotency.entities import (
    IdempotencyClaim,
    IdempotencyIdentity,
    IdempotencyRecord,
    IdempotencyState,
    StoredResponse,
)
from app.common.idempotency.exceptions import (
    IdempotencyKeyInProgressError,
    IdempotencyKeyReusedError,
)
from app.common.idempotency.models import IdempotencyKeyModel

IDEMPOTENCY_KEY_TTL = timedelta(days=7)
IN_PROGRESS_RETRY_DELAY = timedelta(seconds=2)
IN_PROGRESS_STALE_AFTER = timedelta(seconds=60)
CONCURRENT_DUPLICATE_WAIT_MILLISECONDS = 250
IDEMPOTENCY_STORE_DEPENDENCY = "postgresql.idempotency_keys"

_LOCK_NOT_AVAILABLE_SQLSTATE = "55P03"
_BEGIN_ATTEMPTS = 2


def expiry_of(created_at: datetime) -> datetime:
    return created_at + IDEMPOTENCY_KEY_TTL


def in_progress_retry_at(now: datetime) -> datetime:
    return now + IN_PROGRESS_RETRY_DELAY


def resolve_existing(
    record: IdempotencyRecord,
    *,
    scope: str,
    request_hash: str,
    now: datetime,
) -> StoredResponse:
    """Decide the answer for a key that already has a live row.

    Returns the stored first response, or raises the conflict the contract assigns.
    """
    if record.request_hash != request_hash:
        raise IdempotencyKeyReusedError(scope)
    if record.state == IdempotencyState.IN_PROGRESS:
        raise IdempotencyKeyInProgressError(scope, in_progress_retry_at(now))
    if record.state != IdempotencyState.COMPLETED or record.response_status is None:
        raise InvalidDependencyStateError(IDEMPOTENCY_STORE_DEPENDENCY)
    return StoredResponse(status_code=record.response_status, body=record.response_body)


def _is_lock_timeout(error: DBAPIError) -> bool:
    return getattr(error.orig, "sqlstate", None) == _LOCK_NOT_AVAILABLE_SQLSTATE


def _row_of(identity: IdempotencyIdentity) -> tuple[ColumnElement[bool], ...]:
    return (
        IdempotencyKeyModel.scope == identity.scope,
        IdempotencyKeyModel.principal_id == identity.principal_id,
        IdempotencyKeyModel.key == identity.key,
    )


async def delete_for_principal(session: AsyncSession, principal_id: UUID) -> int:
    """Delete every key of one principal, in any scope and state, on the caller's session.

    Account erasure calls it in its own transaction, so no stored response (which may hold
    personal data) outlives the account. Never commits. Returns the number of rows deleted.
    """
    deleted = await session.scalars(
        delete(IdempotencyKeyModel)
        .where(IdempotencyKeyModel.principal_id == principal_id)
        .returning(IdempotencyKeyModel.key)
    )
    return len(deleted.all())


class IdempotencyStore:
    """Reads and writes `idempotency_keys` on the request's own session.

    Nothing here commits the business transaction: the row inserted by `begin` and the response
    stored by `complete` become durable only when the caller commits, and vanish on rollback.
    """

    def __init__(self, session: AsyncSession, clock: Clock = utc_now) -> None:
        self._session = session
        self._clock = clock

    async def begin(
        self,
        identity: IdempotencyIdentity,
        request_hash: str,
    ) -> IdempotencyClaim | StoredResponse:
        """Claim the key for this request, or return the stored response of the first one."""
        for _ in range(_BEGIN_ATTEMPTS):
            now = self._clock()
            if await self._claim(identity, request_hash, now):
                return IdempotencyClaim(identity=identity, created_at=now)
            record = await self._read_live(identity, now)
            if record is not None:
                return resolve_existing(
                    record,
                    scope=identity.scope,
                    request_hash=request_hash,
                    now=now,
                )
        raise IdempotencyKeyInProgressError(identity.scope, in_progress_retry_at(self._clock()))

    async def complete(self, claim: IdempotencyClaim, response: StoredResponse) -> StoredResponse:
        """Store the response on this request's row and return it as the database keeps it."""
        stored = (
            await self._session.execute(
                update(IdempotencyKeyModel)
                .where(
                    *_row_of(claim.identity),
                    IdempotencyKeyModel.state == IdempotencyState.IN_PROGRESS.value,
                    IdempotencyKeyModel.created_at == claim.created_at,
                )
                .values(
                    state=IdempotencyState.COMPLETED.value,
                    response_status=response.status_code,
                    response_body=response.body,
                )
                .returning(
                    IdempotencyKeyModel.response_status,
                    IdempotencyKeyModel.response_body,
                )
            )
        ).one_or_none()
        if stored is None:
            raise InvalidDependencyStateError(IDEMPOTENCY_STORE_DEPENDENCY)
        return StoredResponse(status_code=stored.response_status, body=stored.response_body)

    async def discard_unfinished(self, claim: IdempotencyClaim) -> None:
        """Remove this request's row if it was committed without a stored response."""
        await self._session.rollback()
        await self._session.execute(
            delete(IdempotencyKeyModel).where(
                *_row_of(claim.identity),
                IdempotencyKeyModel.state == IdempotencyState.IN_PROGRESS.value,
                IdempotencyKeyModel.created_at == claim.created_at,
            )
        )
        await self._session.commit()

    async def _claim(
        self,
        identity: IdempotencyIdentity,
        request_hash: str,
        now: datetime,
    ) -> bool:
        """Insert the key as `in_progress`, replacing an expired or abandoned row.

        A concurrent request holding the same key makes the insert wait on the primary key; the
        wait is bounded so the duplicate is answered instead of queued. The claim runs in a
        savepoint: a refused claim rolls back only the savepoint, which also releases the row
        lock and the lock timeout, and leaves earlier work of the transaction intact.
        """
        statement = insert(IdempotencyKeyModel).values(
            scope=identity.scope,
            principal_id=identity.principal_id,
            key=identity.key,
            request_hash=request_hash,
            state=IdempotencyState.IN_PROGRESS.value,
            created_at=now,
            expires_at=expiry_of(now),
        )
        claim_statement = statement.on_conflict_do_update(
            index_elements=[
                IdempotencyKeyModel.scope,
                IdempotencyKeyModel.principal_id,
                IdempotencyKeyModel.key,
            ],
            set_={
                "request_hash": statement.excluded.request_hash,
                "state": statement.excluded.state,
                "response_status": null(),
                "response_body": null(),
                "created_at": statement.excluded.created_at,
                "expires_at": statement.excluded.expires_at,
            },
            where=or_(
                IdempotencyKeyModel.expires_at <= now,
                and_(
                    IdempotencyKeyModel.state == IdempotencyState.IN_PROGRESS.value,
                    IdempotencyKeyModel.created_at <= now - IN_PROGRESS_STALE_AFTER,
                ),
            ),
        ).returning(IdempotencyKeyModel.key)
        savepoint = await self._session.begin_nested()
        try:
            await self._session.execute(
                text(f"SET LOCAL lock_timeout = {CONCURRENT_DUPLICATE_WAIT_MILLISECONDS}")
            )
            claimed_key = await self._session.scalar(claim_statement)
        except DBAPIError as error:
            await savepoint.rollback()
            if _is_lock_timeout(error):
                raise IdempotencyKeyInProgressError(
                    identity.scope,
                    in_progress_retry_at(now),
                ) from error
            raise
        if claimed_key is None:
            await savepoint.rollback()
            return False
        await self._session.execute(text("SET LOCAL lock_timeout TO DEFAULT"))
        await savepoint.commit()
        return True

    async def _read_live(
        self,
        identity: IdempotencyIdentity,
        now: datetime,
    ) -> IdempotencyRecord | None:
        row = (
            await self._session.execute(
                select(
                    IdempotencyKeyModel.request_hash,
                    IdempotencyKeyModel.state,
                    IdempotencyKeyModel.response_status,
                    IdempotencyKeyModel.response_body,
                ).where(*_row_of(identity), IdempotencyKeyModel.expires_at > now)
            )
        ).one_or_none()
        if row is None:
            return None
        return IdempotencyRecord(
            request_hash=row.request_hash,
            state=row.state,
            response_status=row.response_status,
            response_body=row.response_body,
        )
