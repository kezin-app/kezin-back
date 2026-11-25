from datetime import UTC, datetime
from uuid import UUID

from app.modules.users.application.dto import UserPreferencesDto
from app.modules.users.domain.enums import UserLanguage, UserStatus, UserTheme
from app.modules.users.domain.exceptions import (
    ForbiddenUserActionError,
    UserNotFoundError,
    UserPreferencesNotFoundError,
)
from app.modules.users.domain.interfaces.repositories import UnitOfWork, UserRepository


class UpdateUserPreferencesUseCase:
    def __init__(self, user_repository: UserRepository, unit_of_work: UnitOfWork) -> None:
        self._users = user_repository
        self._unit_of_work = unit_of_work

    async def execute(
        self,
        user_id: UUID,
        *,
        language: UserLanguage | None = None,
        theme: UserTheme | None = None,
        push_notifications_enabled: bool | None = None,
        email_notifications_enabled: bool | None = None,
        marketing_notifications_enabled: bool | None = None,
    ) -> UserPreferencesDto:
        user = await self._users.get_by_id(user_id)
        if user is None:
            raise UserNotFoundError()
        if user.status != UserStatus.ACTIVE:
            raise ForbiddenUserActionError()
        try:
            preferences = await self._users.update_preferences(
                user_id=user_id,
                language=language,
                theme=theme,
                push_notifications_enabled=push_notifications_enabled,
                email_notifications_enabled=email_notifications_enabled,
                marketing_notifications_enabled=marketing_notifications_enabled,
                now=datetime.now(UTC),
            )
            if preferences is None:
                await self._unit_of_work.rollback()
                raise UserPreferencesNotFoundError()
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise
        return UserPreferencesDto.from_entity(preferences)
