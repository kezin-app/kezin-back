import logging
from datetime import timedelta

from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.consents import ConsentStatusReader
from app.common.events.outbox import EventOutbox
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.auth.application.dto import RefreshResultDto, SessionTokensDto
from app.modules.auth.application.mappers.account_mapper import (
    account_for_session,
    account_restriction_for,
    session_scope_for,
)
from app.modules.auth.application.operations.record_activity_day_operation import (
    record_activity_day,
)
from app.modules.auth.application.operations.revoke_account_sessions_operation import (
    revoke_account_sessions,
)
from app.modules.auth.application.operations.sign_access_token_operation import sign_access_token
from app.modules.auth.domain.enums import RevokeReason, SessionKind
from app.modules.auth.domain.exceptions import (
    AccountNotAvailableError,
    RefreshTokenInvalidError,
    SessionExpiredError,
    SessionRevokedError,
)
from app.modules.auth.domain.interfaces.integrations import AccessTokenSigner, RefreshTokenGenerator
from app.modules.auth.domain.interfaces.repositories import AuthRepository, UnitOfWork

logger = logging.getLogger(__name__)


class RefreshTokenUseCase:
    """`auth_refresh_token` (auth.yaml; BRQ-01 S8.1, A18, A19, A22).

    The opaque refresh token is single use. The session row is locked by the token's hash; a
    current token is rotated in place (the old hash becomes `previous_refresh_token_hash`), the
    lifetime moves to 30 days from now (D-5) and `last_active_at` to now. The scope and the
    restriction are re-derived from the current `AccountSummary`, `consent_required` from
    `ConsentStatusReader`. An `app` session records the user's `auth_user_activity_days` row
    for the day in the same transaction (auth.md §2.4).

    A token equal to a session's previous hash is a reuse: that session is revoked
    (`token_reuse`, D-10) and the answer is REFRESH_TOKEN_INVALID, like an unknown token. Two
    concurrent refreshes with one token queue on the row lock; the second no longer matches the
    current hash after the first commits, so it is handled as a reuse.
    """

    def __init__(
        self,
        auth_repository: AuthRepository,
        account_reader: AccountReader,
        consent_reader: ConsentStatusReader,
        outbox: EventOutbox,
        access_token_signer: AccessTokenSigner,
        refresh_token_generator: RefreshTokenGenerator,
        access_state_store: AccessStateStore,
        unit_of_work: UnitOfWork,
        *,
        refresh_expire_days: int,
        clock: Clock = utc_now,
    ) -> None:
        self._auth = auth_repository
        self._accounts = account_reader
        self._consents = consent_reader
        self._outbox = outbox
        self._tokens = access_token_signer
        self._refresh_tokens = refresh_token_generator
        self._access_state = access_state_store
        self._unit_of_work = unit_of_work
        self._refresh_ttl = timedelta(days=refresh_expire_days)
        self._clock = clock

    async def execute(self, refresh_token: str) -> RefreshResultDto:
        token_hash = self._refresh_tokens.hash(refresh_token)
        try:
            session = await self._auth.get_session_by_refresh_hash_for_update(token_hash)
            if session is None:
                await self._revoke_on_reuse(token_hash)
                raise RefreshTokenInvalidError()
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
                raise RefreshTokenInvalidError() from exc
            scope = session_scope_for(summary)
            consent_required = await self._consents.has_pending_consents(session.user_id)
            new_refresh_token = self._refresh_tokens.generate()
            expires_at = now + self._refresh_ttl
            await self._auth.rotate_refresh_token(
                session.id,
                refresh_token_hash=self._refresh_tokens.hash(new_refresh_token),
                previous_refresh_token_hash=token_hash,
                scope=scope.value,
                expires_at=expires_at,
                last_active_at=now,
            )
            if session.kind == SessionKind.APP.value:
                await record_activity_day(self._auth, user_id=session.user_id, at=now)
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
        # The cached session state still holds the old expiry; the next request reads it again.
        # The rotation is committed: a Redis failure here must not cost the client its new pair
        # (its retry would be a reuse); the stale entry expires with the cache TTL.
        try:
            await self._access_state.forget_sessions([session.id])
        except DependencyUnavailableError:
            logger.warning("refresh_cache_forget_failed session_id=%s", session.id, exc_info=True)
        return RefreshResultDto(
            tokens=SessionTokensDto(
                access_token=access.token,
                refresh_token=new_refresh_token,
                access_expires_at=access.expires_at,
                refresh_expires_at=expires_at,
            ),
            consent_required=consent_required,
            session_scope=scope,
            account_restriction=account_restriction_for(summary),
        )

    async def _revoke_on_reuse(self, token_hash: str) -> None:
        """A rotated token presented again: revoke its session and commit the revocation.

        The previous token of a session that is revoked already is SESSION_REVOKED, not a
        reuse. As in every revocation, the tombstone is written before the commit (fail
        closed): a Redis failure rolls the revocation back and answers DEPENDENCY_UNAVAILABLE,
        and the next presentation of the token is detected as a reuse again.
        """
        reused = await self._auth.get_session_by_previous_refresh_hash_for_update(token_hash)
        if reused is None:
            return
        if reused.revoked_at is not None:
            raise SessionRevokedError()
        logger.warning("refresh_token_reused session_id=%s", reused.id)
        revoked = await revoke_account_sessions(
            self._auth,
            self._outbox,
            user_id=reused.user_id,
            session_ids=[reused.id],
            reason=RevokeReason.TOKEN_REUSE.value,
            revoked_by_session_id=None,
            at=self._clock(),
        )
        try:
            await self._access_state.mark_sessions_revoked(revoked)
        except DependencyUnavailableError:
            logger.error(
                "refresh_reuse_revocation_rolled_back session_id=%s", reused.id, exc_info=True
            )
            raise
        await self._unit_of_work.commit()
