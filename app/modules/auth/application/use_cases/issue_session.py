from datetime import timedelta
from uuid import UUID, uuid4

from app.common.authorization.restriction import SessionScope
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.sessions import IssuedTokens, SessionDevice
from app.common.events.outbox import EventOutbox
from app.modules.auth.application.mappers.account_mapper import (
    account_for_session,
    session_scope_for,
)
from app.modules.auth.application.operations.record_activity_day_operation import (
    record_activity_day,
)
from app.modules.auth.application.operations.sign_access_token_operation import sign_access_token
from app.modules.auth.domain.entities import AuthSession
from app.modules.auth.domain.enums import SessionKind
from app.modules.auth.domain.events import session_created_event
from app.modules.auth.domain.interfaces.integrations import (
    AccessTokenSigner,
    RefreshTokenGenerator,
)
from app.modules.auth.domain.interfaces.repositories import AuthRepository


class IssueSessionUseCase:
    """`SessionService.issue_session` (`app/common/contracts/sessions.py`): works in the caller's
    transaction and never commits.

    Derives the scope from `AccountSummary.status`, writes one `auth_sessions` row (only the
    refresh token's SHA-256 is stored; 30 days, D-5), records the user's
    `auth_user_activity_days` row for the day (auth.md §2.4) and emits `auth.session.created`.
    It raises `ACCOUNT_DELETION_PENDING` for an account waiting for deletion, and
    `AccountNotAvailableError` (a caller defect) for an unknown or deleted one.
    """

    def __init__(
        self,
        auth_repository: AuthRepository,
        account_reader: AccountReader,
        outbox: EventOutbox,
        access_token_signer: AccessTokenSigner,
        refresh_token_generator: RefreshTokenGenerator,
        *,
        refresh_ttl: timedelta,
        clock: Clock = utc_now,
    ) -> None:
        self._auth = auth_repository
        self._accounts = account_reader
        self._outbox = outbox
        self._tokens = access_token_signer
        self._refresh_tokens = refresh_token_generator
        self._refresh_ttl = refresh_ttl
        self._clock = clock

    async def execute(self, user_id: UUID, device: SessionDevice) -> IssuedTokens:
        summary = account_for_session(await self._accounts.get_account_summary(user_id))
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
        await self._auth.add_session(auth_session)
        await record_activity_day(self._auth, user_id=user_id, at=now)
        await self._outbox.emit(session_created_event(auth_session))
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
