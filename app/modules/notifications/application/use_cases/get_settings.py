from uuid import UUID

from app.modules.notifications.application.dto import SettingsDto
from app.modules.notifications.application.mappers.settings_mapper import to_settings_dto
from app.modules.notifications.domain.interfaces.repositories import SettingRepository


class GetSettingsUseCase:
    """`notifications_get_settings` (BRQ-10 S2 step 1, S3 step 3, R1, R2, 4.7; BRQ-08 R4).

    The 15 service types in order: optional ones as switched (on when never changed), locked
    ones on with `can_disable` false. Marketing is not here: it follows consent C5 (users)."""

    def __init__(self, settings: SettingRepository) -> None:
        self._settings = settings

    async def execute(self, user_id: UUID) -> SettingsDto:
        return to_settings_dto(await self._settings.list_switches(user_id))
