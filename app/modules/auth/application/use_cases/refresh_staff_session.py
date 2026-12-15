import logging
from datetime import datetime
from uuid import UUID

from app.common.authorization.enums import StaffRole
from app.common.authorization.exceptions import AccountBannedError, AccountSuspendedError
from app.common.authorization.repositories import AccessStateStore
from app.common.authorization.restriction import SessionScope
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader, AccountSummary
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.auth.application.dto import StaffIdentityDto, StaffSignedInDto
from app.modules.auth.application.operations.get_staff_display_name_operation import (
    get_staff_display_name,
)
from app.modules.auth.application.operations.revoke_account_sessions_operation import (
    revoke_account_sessions,
)
from app.modules.auth.application.operations.revoke_reused_refresh_token_operation import (
    revoke_reused_refresh_token,
)
from app.modules.auth.application.operations.sign_access_token_operation import sign_access_token
from app.modules.auth.domain.entities import AuthSession, StaffCredentials
from app.modules.auth.domain.enums import RevokeReason, SessionKind
from app.modules.auth.domain.exceptions import (
    RefreshTokenInvalidError,
    SessionIdleExpiredError,
    SessionRevokedError,
)
from app.modules.auth.domain.interfaces.integrations import AccessTokenSigner, RefreshTokenGenerator
from app.modules.auth.domain.interfaces.repositories import AuthRepository, UnitOfWork
from app.modules.auth.domain.interfaces.stores import StaffActivityStore
from app.modules.auth.domain.rules.staff_sign_in import idle_expires_at, is_idle

logger = logging.getLogger(__name__)

_STAFF_ROLES = frozenset(role.value for role in StaffRole)


class RefreshStaffSessionUseCase:
    """`admin_auth_refresh_token` (auth.yaml; BRQ-13 A16, R11; Decisions D-8, D-10).

    The refresh token comes from the `kezin_staff_refresh` cookie; a missing cookie, an unknown
    token and the token of an `app` session are REFRESH_TOKEN_INVALID. One transaction. Lock
    order: the session row found by the token hash (the reuse path locks the row found by the
    previous hash instead); the credentials and the account are read without a lock. The clock is
    read once.

    A token equal to a session's previous hash is a reuse: that session is revoked (`token_reuse`)
    and the answer is REFRESH_TOKEN_INVALID. A revoked session is SESSION_REVOKED. A session
    without activity for 30 minutes (the key `auth:staff_activity:{sid}` is absent or older than
    30 minutes at the clock) is revoked with `idle_timeout` (tombstone before the commit, fail
    closed), the revocation is committed, and the answer is SESSION_IDLE_EXPIRED. A refresh is not
    activity: a client that refreshes every five minutes without making a request must not keep
    the session alive, so the key is only read here. The row then follows it: `last_active_at` =
    last activity and `expires_at` = last activity + 30 minutes (auth.md §2.2). A Redis failure
    fails the refresh (fail closed).

    A suspended or banned account answers ACCOUNT_SUSPENDED / ACCOUNT_BANNED; an account that is
    unknown, deleted, deletion-pending or no longer staff, and credentials that are gone or
    disabled, answer REFRESH_TOKEN_INVALID. The token is rotated in place (the old hash becomes
    `previous_refresh_token_hash`) and returned for the cookie only. As in the app refresh, the
    cached session state is forgotten after the commit; a Redis failure there is logged only.
    """

    def __init__(
        self,
        auth_repository: AuthRepository,
        account_reader: AccountReader,
        person_reader: PersonReader,
        outbox: EventOutbox,
        access_token_signer: AccessTokenSigner,
        refresh_token_generator: RefreshTokenGenerator,
        activity_store: StaffActivityStore,
        access_state_store: AccessStateStore,
        unit_of_work: UnitOfWork,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._auth = auth_repository
        self._accounts = account_reader
        self._people = person_reader
        self._outbox = outbox
        self._tokens = access_token_signer
        self._refresh_tokens = refresh_token_generator
        self._activity = activity_store
        self._access_state = access_state_store
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, refresh_token: str | None) -> StaffSignedInDto:
        if not refresh_token:
            raise RefreshTokenInvalidError()
        try:
            session_id, result = await self._refresh(self._refresh_tokens.hash(refresh_token))
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise
        if result is None:
            raise SessionIdleExpiredError()
        # The cached session state still holds the old expiry; the next request reads it again.
        # The rotation is committed: a Redis failure here must not cost the client its new pair
        # (its retry would be a reuse); the stale entry expires with the cache TTL.
        try:
            await self._access_state.forget_sessions([session_id])
        except DependencyUnavailableError:
            logger.warning("refresh_cache_forget_failed session_id=%s", session_id, exc_info=True)
        return result

    async def _refresh(self, token_hash: str) -> tuple[UUID, StaffSignedInDto | None]:
        """The refreshed session, or None when the session was ended as idle (to be committed)."""
        now = self._clock()
        session = await self._auth.get_session_by_refresh_hash_for_update(token_hash)
        if session is None:
            if await revoke_reused_refresh_token(
                self._auth,
                self._outbox,
                self._access_state,
                token_hash=token_hash,
                kind=SessionKind.STAFF,
                at=now,
            ):
                await self._unit_of_work.commit()
            raise RefreshTokenInvalidError()
        if session.kind != SessionKind.STAFF.value:
            raise RefreshTokenInvalidError()
        if session.revoked_at is not None:
            raise SessionRevokedError()
        last_activity = await self._activity.get(session.id)
        if last_activity is None or is_idle(last_activity, now):
            await self._end_idle_session(session, now)
            return session.id, None
        summary, credentials = await self._usable_account(session)
        display_name = await get_staff_display_name(self._people, credentials)
        if display_name is None:
            raise RefreshTokenInvalidError()
        new_refresh_token = self._refresh_tokens.generate()
        expires_at = idle_expires_at(last_activity)
        await self._auth.rotate_refresh_token(
            session.id,
            refresh_token_hash=self._refresh_tokens.hash(new_refresh_token),
            previous_refresh_token_hash=token_hash,
            scope=SessionScope.FULL.value,
            expires_at=expires_at,
            last_active_at=last_activity,
        )
        access = sign_access_token(
            self._tokens,
            summary=summary,
            session_id=session.id,
            kind=SessionKind.STAFF.value,
            scope=SessionScope.FULL,
        )
        return session.id, StaffSignedInDto(
            access_token=access.token,
            refresh_token=new_refresh_token,
            access_expires_at=access.expires_at,
            idle_expires_at=expires_at,
            staff=StaffIdentityDto(
                user_id=credentials.user_id,
                email=credentials.email,
                display_name=display_name,
                role=summary.role,
                is_emergency=credentials.is_emergency,
            ),
        )

    async def _end_idle_session(self, session: AuthSession, now: datetime) -> None:
        logger.info("staff_session_idle_expired session_id=%s", session.id)
        revoked = await revoke_account_sessions(
            self._auth,
            self._outbox,
            user_id=session.user_id,
            session_ids=[session.id],
            reason=RevokeReason.IDLE_TIMEOUT.value,
            revoked_by_session_id=None,
            at=now,
        )
        await self._access_state.mark_sessions_revoked(revoked)

    async def _usable_account(
        self, session: AuthSession
    ) -> tuple[AccountSummary, StaffCredentials]:
        summary = await self._accounts.get_account_summary(session.user_id)
        if (
            summary is None
            or summary.role not in _STAFF_ROLES
            or summary.status in ("deleted", "deletion_requested")
        ):
            logger.warning("staff_refresh_refused session_id=%s reason=account", session.id)
            raise RefreshTokenInvalidError()
        if summary.status in ("suspended", "banned"):
            error_type = (
                AccountSuspendedError if summary.status == "suspended" else AccountBannedError
            )
            raise error_type(
                blocked_until=summary.status_until,
                status_reason_code=summary.status_reason_code,
                appeal_case_id=summary.appeal_decision_id,
            )
        credentials = next(iter(await self._auth.list_staff_credentials([session.user_id])), None)
        if credentials is None or credentials.disabled_at is not None:
            logger.warning("staff_refresh_refused session_id=%s reason=credentials", session.id)
            raise RefreshTokenInvalidError()
        return summary, credentials
