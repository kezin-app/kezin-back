"""Auth implementation of the `SessionService` port (`app/common/contracts/sessions.py`)."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.repositories import AccessStateStore
from app.common.authorization.restriction import SessionScope
from app.common.contracts.accounts import AccountReader
from app.common.contracts.sessions import IssuedTokens, SessionDevice, SessionService
from app.common.events.outbox import EventOutbox
from app.modules.auth.application.activity_days import record_activity_day
from app.modules.auth.application.sessions import (
    account_for_session,
    revoke_user_sessions,
    session_created_event,
    session_scope_for,
    sign_access_token,
)
from app.modules.auth.domain.entities import AuthSession
from app.modules.auth.domain.enums import SessionKind
from app.modules.auth.domain.repositories import AuthRepository
from app.modules.auth.domain.services import RefreshTokenService, TokenService

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


class AuthSessionService(SessionService):
    """Writing port (AD-3): works on the caller's `AsyncSession` and never commits.

    `issue_session` derives the scope from `AccountSummary.status`, writes one `auth_sessions`
    row (only the refresh token's SHA-256 is stored; 30 days, D-5), records the user's
    `auth_user_activity_days` row for the day (auth.md §2.4) and emits `auth.session.created`.
    It raises `ACCOUNT_DELETION_PENDING` for an account waiting for deletion, and
    `AccountNotAvailableError` (a caller defect) for an unknown or deleted one.

    `revoke_all_sessions` locks the user's active sessions in ascending id order, revokes them
    with the given reason and emits `auth.session.revoked` per session; an unknown user revokes
    0. A revocation tombstone is written for each revoked session right away (the cache TTL), so
    no request can cache it as active again. If the caller then rolls back, the sessions answer
    SESSION_REVOKED until the tombstone expires (fail closed).
    """

    def __init__(
        self,
        *,
        repository_for: Callable[[AsyncSession], AuthRepository],
        account_reader_for: Callable[[AsyncSession], AccountReader],
        outbox_for: Callable[[AsyncSession], EventOutbox],
        tokens: TokenService,
        refresh_tokens: RefreshTokenService,
        access_state: AccessStateStore,
        refresh_expire_days: int,
        clock: Clock = utc_now,
    ) -> None:
        if refresh_expire_days < 1:
            raise ValueError("the refresh lifetime must be at least one day")
        self._repository_for = repository_for
        self._account_reader_for = account_reader_for
        self._outbox_for = outbox_for
        self._tokens = tokens
        self._refresh_tokens = refresh_tokens
        self._access_state = access_state
        self._refresh_ttl = timedelta(days=refresh_expire_days)
        self._clock = clock

    async def issue_session(
        self, session: AsyncSession, user_id: UUID, device: SessionDevice
    ) -> IssuedTokens:
        summary = account_for_session(
            await self._account_reader_for(session).get_account_summary(user_id)
        )
        scope = session_scope_for(summary)
        now = self._clock()
        refresh_token = self._refresh_tokens.generate()
        auth_session = AuthSession(
            id=uuid4(),
            user_id=user_id,
            kind=SessionKind.APP.value,
            platform=device.platform,
            scope=scope.value,
            device_label=device.device_label,
            app_version=device.app_version,
            refresh_token_hash=self._refresh_tokens.hash(refresh_token),
            previous_refresh_token_hash=None,
            created_at=now,
            last_active_at=now,
            expires_at=now + self._refresh_ttl,
        )
        repository = self._repository_for(session)
        await repository.add_session(auth_session)
        await record_activity_day(repository, user_id=user_id, at=now)
        await self._outbox_for(session).emit(session_created_event(auth_session))
        access = sign_access_token(
            self._tokens,
            summary=summary,
            session_id=auth_session.id,
            kind=auth_session.kind,
            scope=scope,
        )
        return IssuedTokens(
            access_token=access.token,
            refresh_token=refresh_token,
            access_expires_at=access.expires_at,
            refresh_expires_at=auth_session.expires_at,
            session_scope="full" if scope is SessionScope.FULL else "account_restricted",
        )

    async def revoke_all_sessions(
        self,
        session: AsyncSession,
        user_id: UUID,
        reason: Literal["account_status", "account_linked"],
    ) -> int:
        repository = self._repository_for(session)
        session_ids = await repository.lock_active_session_ids(user_id)
        revoked = await revoke_user_sessions(
            repository,
            self._outbox_for(session),
            user_id=user_id,
            session_ids=session_ids,
            reason=reason,
            revoked_by_session_id=None,
            at=self._clock(),
        )
        await self._access_state.mark_sessions_revoked(revoked)
        return len(revoked)
