"""Auth implementation of the `SessionService` port (`app/common/contracts/sessions.py`)."""

from collections.abc import Callable
from datetime import timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.sessions import IssuedTokens, SessionDevice, SessionService
from app.common.events.outbox import EventOutbox
from app.modules.auth.application.use_cases.issue_session import IssueSessionUseCase
from app.modules.auth.application.use_cases.revoke_all_sessions import RevokeAllSessionsUseCase
from app.modules.auth.domain.interfaces.integrations import (
    AccessTokenSigner,
    RefreshTokenGenerator,
)
from app.modules.auth.domain.interfaces.repositories import AuthRepository


class AuthSessionService(SessionService):
    """Writing port (AD-3): works on the caller's `AsyncSession` and never commits.

    `issue_session` runs `IssueSessionUseCase` and `revoke_all_sessions` runs
    `RevokeAllSessionsUseCase`, each built on the caller's session; their docstrings state what
    is written, emitted and raised.
    """

    def __init__(
        self,
        *,
        repository_for: Callable[[AsyncSession], AuthRepository],
        account_reader_for: Callable[[AsyncSession], AccountReader],
        outbox_for: Callable[[AsyncSession], EventOutbox],
        tokens: AccessTokenSigner,
        refresh_tokens: RefreshTokenGenerator,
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
        use_case = IssueSessionUseCase(
            self._repository_for(session),
            self._account_reader_for(session),
            self._outbox_for(session),
            self._tokens,
            self._refresh_tokens,
            refresh_ttl=self._refresh_ttl,
            clock=self._clock,
        )
        return await use_case.execute(user_id, device)

    async def revoke_all_sessions(
        self,
        session: AsyncSession,
        user_id: UUID,
        reason: Literal["account_status", "account_linked"],
    ) -> int:
        use_case = RevokeAllSessionsUseCase(
            self._repository_for(session),
            self._outbox_for(session),
            self._access_state,
            clock=self._clock,
        )
        return await use_case.execute(user_id, reason)
