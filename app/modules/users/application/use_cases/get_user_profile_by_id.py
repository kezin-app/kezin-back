from uuid import UUID

from app.modules.users.application.dto import UserProfileDto
from app.modules.users.domain.enums import UserRole
from app.modules.users.domain.exceptions import UserNotFoundError, UserProfileNotFoundError
from app.modules.users.domain.interfaces.repositories import UserRepository
from app.modules.users.domain.rules.permissions import ensure_can_manage_target


class GetUserProfileByIdUseCase:
    def __init__(self, user_repository: UserRepository) -> None:
        self._users = user_repository

    async def execute(self, actor_role: UserRole, user_id: UUID) -> UserProfileDto:
        target = await self._users.get_by_id(user_id)
        if target is None:
            raise UserNotFoundError()
        ensure_can_manage_target(actor_role, target)
        profile = await self._users.get_profile(user_id)
        if profile is None:
            raise UserProfileNotFoundError()
        return UserProfileDto.from_entity(profile)
