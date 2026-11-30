from uuid import UUID

from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.contracts.staff_credentials import StaffCredentialsNotFound
from app.common.events.outbox import EventOutbox
from app.modules.auth.application.operations.revoke_all_user_sessions_operation import (
    revoke_all_user_sessions,
)
from app.modules.auth.domain.interfaces.repositories import AuthRepository


class DisableStaffAccountUseCase:
    """`StaffCredentialService.disable`: works in the caller's transaction and never commits.

    Sets `disabled_at` (an account that is disabled keeps its first time) and revokes every
    session with reason `account_status`. Raises `StaffCredentialsNotFound` without credentials.
    Lock order: the users row (caller), the credentials row, then the sessions in ascending id.
    The clock is read once.
    """

    def __init__(
        self,
        auth_repository: AuthRepository,
        outbox: EventOutbox,
        access_state: AccessStateStore,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._auth = auth_repository
        self._outbox = outbox
        self._access_state = access_state
        self._clock = clock

    async def execute(self, user_id: UUID) -> None:
        now = self._clock()
        credentials = await self._auth.lock_staff_credentials(user_id)
        if credentials is None:
            raise StaffCredentialsNotFound()
        if credentials.disabled_at is None:
            await self._auth.set_staff_disabled_at(user_id, now)
        await revoke_all_user_sessions(
            self._auth,
            self._outbox,
            self._access_state,
            user_id=user_id,
            reason="account_status",
            at=now,
        )
