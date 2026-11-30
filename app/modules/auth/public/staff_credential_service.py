"""Auth implementation of the `StaffCredentialService` port
(`app/common/contracts/staff_credentials.py`)."""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.contracts.staff_credentials import StaffCredentialService, StaffSetupInvite
from app.common.events.outbox import EventOutbox
from app.modules.auth.application.use_cases.create_staff_credentials import (
    CreateStaffCredentialsUseCase,
)
from app.modules.auth.application.use_cases.disable_staff_account import DisableStaffAccountUseCase
from app.modules.auth.application.use_cases.enable_staff_account import EnableStaffAccountUseCase
from app.modules.auth.application.use_cases.reissue_staff_setup_link import (
    ReissueStaffSetupLinkUseCase,
)
from app.modules.auth.application.use_cases.revoke_staff_sessions import (
    RevokeStaffSessionsUseCase,
)
from app.modules.auth.domain.interfaces.integrations import SetupTokenGenerator
from app.modules.auth.domain.interfaces.repositories import AuthRepository


class AuthStaffCredentialService(StaffCredentialService):
    """Writing port (AD-3): works on the caller's `AsyncSession` and never commits.

    Each method runs one use case built on the caller's session; their docstrings state what is
    written, emitted and raised. Lock order: users row (caller) -> `auth_staff_credentials` row
    -> the user's `auth_sessions` rows (ascending id).
    """

    def __init__(
        self,
        *,
        repository_for: Callable[[AsyncSession], AuthRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
        access_state: AccessStateStore,
        setup_tokens: SetupTokenGenerator,
        clock: Clock = utc_now,
    ) -> None:
        self._repository_for = repository_for
        self._outbox_for = outbox_for
        self._access_state = access_state
        self._setup_tokens = setup_tokens
        self._clock = clock

    async def create_credentials(
        self, session: AsyncSession, user_id: UUID, email: str, is_emergency: bool
    ) -> StaffSetupInvite:
        use_case = CreateStaffCredentialsUseCase(
            self._repository_for(session), self._setup_tokens, clock=self._clock
        )
        return await use_case.execute(user_id, email, is_emergency)

    async def reissue_setup_link(self, session: AsyncSession, user_id: UUID) -> StaffSetupInvite:
        use_case = ReissueStaffSetupLinkUseCase(
            self._repository_for(session),
            self._outbox_for(session),
            self._access_state,
            self._setup_tokens,
            clock=self._clock,
        )
        return await use_case.execute(user_id)

    async def revoke_staff_sessions(self, session: AsyncSession, user_id: UUID) -> int:
        use_case = RevokeStaffSessionsUseCase(
            self._repository_for(session),
            self._outbox_for(session),
            self._access_state,
            clock=self._clock,
        )
        return await use_case.execute(user_id)

    async def disable(self, session: AsyncSession, user_id: UUID) -> None:
        use_case = DisableStaffAccountUseCase(
            self._repository_for(session),
            self._outbox_for(session),
            self._access_state,
            clock=self._clock,
        )
        await use_case.execute(user_id)

    async def enable(self, session: AsyncSession, user_id: UUID) -> None:
        await EnableStaffAccountUseCase(self._repository_for(session)).execute(user_id)
