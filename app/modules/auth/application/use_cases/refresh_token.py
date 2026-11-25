from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from app.common.authorization.repositories import AccessStateStore
from app.common.contracts.accounts import AccountReader
from app.common.events.outbox import EventOutbox
from app.modules.auth.application.dto import TokenPairDto, UnitOfWork
from app.modules.auth.application.sessions import (
    account_for_session,
    revoke_user_sessions,
    session_scope_for,
    sign_access_token,
)
from app.modules.auth.domain.enums import RevokeReason
from app.modules.auth.domain.exceptions import (
    AccountNotAvailableError,
    InvalidRefreshTokenError,
    SessionExpiredError,
    SessionRevokedError,
)
from app.modules.auth.domain.repositories import AuthRepository
from app.modules.auth.domain.services import RefreshTokenService, TokenService

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


class RefreshTokenUseCase:
    """Template `POST /v1/auth/refresh` over `auth_sessions` (replaced in story 3).

    The opaque refresh token is single use: it is rotated in place, the previous hash is kept,
    and presenting the previous token again revokes the session (`token_reuse`, D-10). The
    scope is re-derived from the current account status and the lifetime moves to 30 days from
    now (D-5).
    """

    def __init__(
        self,
        auth_repository: AuthRepository,
        account_reader: AccountReader,
        outbox: EventOutbox,
        token_service: TokenService,
        refresh_token_service: RefreshTokenService,
        access_state_store: AccessStateStore,
        unit_of_work: UnitOfWork,
        *,
        refresh_expire_days: int,
        clock: Clock = utc_now,
    ) -> None:
        self._auth = auth_repository
        self._accounts = account_reader
        self._outbox = outbox
        self._tokens = token_service
        self._refresh_tokens = refresh_token_service
        self._access_state = access_state_store
        self._unit_of_work = unit_of_work
        self._refresh_ttl = timedelta(days=refresh_expire_days)
        self._clock = clock

    async def execute(self, refresh_token: str) -> TokenPairDto:
        token_hash = self._refresh_tokens.hash(refresh_token)
        try:
            session = await self._auth.get_session_by_refresh_hash_for_update(token_hash)
            if session is None:
                await self._revoke_on_reuse(token_hash)
                raise InvalidRefreshTokenError()
            now = self._clock()
            if session.revoked_at is not None:
                raise SessionRevokedError()
            if session.expires_at <= now:
                raise SessionExpiredError()
            try:
                summary = account_for_session(
                    await self._accounts.get_account_summary(session.user_id)
                )
            except AccountNotAvailableError as exc:
                raise InvalidRefreshTokenError() from exc
            scope = session_scope_for(summary)
            new_refresh_token = self._refresh_tokens.generate()
            await self._auth.rotate_refresh_token(
                session.id,
                refresh_token_hash=self._refresh_tokens.hash(new_refresh_token),
                previous_refresh_token_hash=token_hash,
                scope=scope.value,
                expires_at=now + self._refresh_ttl,
                last_active_at=now,
            )
            access = sign_access_token(
                self._tokens,
                summary=summary,
                session_id=session.id,
                kind=session.kind,
                scope=scope,
            )
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise
        await self._access_state.forget_sessions([session.id])
        return TokenPairDto(access_token=access.token, refresh_token=new_refresh_token)

    async def _revoke_on_reuse(self, token_hash: str) -> None:
        """A rotated token presented again: revoke its session, keep the revocation."""
        reused = await self._auth.get_session_by_previous_refresh_hash_for_update(token_hash)
        if reused is None:
            return
        revoked = await revoke_user_sessions(
            self._auth,
            self._outbox,
            user_id=reused.user_id,
            session_ids=[reused.id],
            reason=RevokeReason.TOKEN_REUSE.value,
            revoked_by_session_id=None,
            at=self._clock(),
        )
        await self._unit_of_work.commit()
        await self._access_state.mark_sessions_revoked(revoked)
