from uuid import UUID

from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.contracts.staff_credentials import StaffCredentialsNotFound
from app.common.events.outbox import EventOutbox
from app.modules.auth.application.operations.revoke_all_user_sessions_operation import (
    revoke_all_user_sessions,
)
from app.modules.auth.domain.interfaces.repositories import AuthRepository


class RevokeStaffSessionsUseCase:
    """`StaffCredentialService.revoke_staff_sessions`: works in the caller's transaction and
    never commits.

    Revokes every session of the staff member that is not revoked, with reason `account_status`,
    and emits `auth.session.revoked` per session. Returns how many were revoked. Raises
    `StaffCredentialsNotFound` without credentials. Lock order: the users row (caller), the
    credentials row, then the sessions in ascending id. The clock is read once.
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

    async def execute(self, user_id: UUID) -> int:
        now = self._clock()
        if await self._auth.lock_staff_credentials(user_id) is None:
            raise StaffCredentialsNotFound()
        return await revoke_all_user_sessions(
            self._auth,
            self._outbox,
            self._access_state,
            user_id=user_id,
            reason="account_status",
            at=now,
        )
