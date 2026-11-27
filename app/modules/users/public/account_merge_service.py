"""users `AccountMergeService` (`_ports.md`; BRQ-01 A12, AC8; AD-10)."""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.repositories import AccessStateStore
from app.common.contracts.sessions import SessionService
from app.common.events.outbox import EventOutbox
from app.modules.users.application.use_cases.close_provisional_account import (
    CloseProvisionalAccountUseCase,
)
from app.modules.users.domain.interfaces.repositories import AccountHoldRepository


class UsersAccountMergeService:
    """Writing port: runs `CloseProvisionalAccountUseCase` on the caller's session and never
    commits. Adds the `merge` hold and emits `users.user.merged` and `users.user.status_changed`;
    raises `AccountMergeNotAllowed`."""

    def __init__(
        self,
        *,
        holds_for: Callable[[AsyncSession], AccountHoldRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
        sessions: SessionService,
        access_state: AccessStateStore,
    ) -> None:
        self._holds_for = holds_for
        self._outbox_for = outbox_for
        self._sessions = sessions
        self._access_state = access_state

    async def close_provisional_account(
        self, session: AsyncSession, user_id: UUID, merged_into_user_id: UUID
    ) -> None:
        use_case = CloseProvisionalAccountUseCase(
            self._holds_for(session),
            self._outbox_for(session),
            self._sessions,
            self._access_state,
            session,
        )
        await use_case.execute(user_id, merged_into_user_id)
