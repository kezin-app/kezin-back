from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.authorization.repositories import AccessStateStore
from app.common.contracts.sessions import SessionService
from app.modules.users.application.dto import UserDto
from app.modules.users.domain.enums import UserRole, UserStatus
from app.modules.users.domain.exceptions import InvalidUserStatusTransitionError, UserNotFoundError
from app.modules.users.domain.interfaces.repositories import UnitOfWork, UserRepository
from app.modules.users.domain.rules.permissions import ensure_can_manage_target


class ApproveUserDeletionRequestUseCase:
    def __init__(
        self,
        user_repository: UserRepository,
        session_service: SessionService,
        session: AsyncSession,
        access_state_store: AccessStateStore,
        unit_of_work: UnitOfWork,
    ) -> None:
        self._users = user_repository
        self._sessions = session_service
        self._session = session
        self._access_state = access_state_store
        self._unit_of_work = unit_of_work

    async def execute(self, actor_role: UserRole, user_id: UUID) -> UserDto:
        target = await self._users.get_by_id(user_id)
        if target is None:
            raise UserNotFoundError()
        ensure_can_manage_target(actor_role, target)
        if target.status != UserStatus.DELETION_REQUESTED:
            raise InvalidUserStatusTransitionError()
        try:
            updated = await self._users.update_status(user_id, UserStatus.DELETED)
            if updated is None:
                await self._unit_of_work.rollback()
                raise UserNotFoundError()
            # The single revocation path (D-10): auth revokes and emits in this transaction.
            await self._sessions.revoke_all_sessions(self._session, user_id, "account_status")
            await self._access_state.set_authorization_version(
                updated.id, updated.authorization_version
            )
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise
        return UserDto.from_entity(updated)
