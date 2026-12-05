from collections.abc import Sequence
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.notifications.application.dto import SettingsDto
from app.modules.notifications.application.mappers.settings_mapper import to_settings_dto
from app.modules.notifications.domain.entities import SettingChange
from app.modules.notifications.domain.interfaces.repositories import SettingRepository, UnitOfWork
from app.modules.notifications.domain.rules.settings import switches_to_store


class UpdateSettingsUseCase:
    """`notifications_update_settings` (BRQ-10 A2, R1, R9, AC1, AC2, AC13; BRQ-08 R4).

    Stores the switches of optional types and commits; the change applies to notifications
    created after it. Turning a locked type off is NOTIFICATION_TYPE_LOCKED and changes nothing;
    turning one on is a no-op. Returns the settings after the change."""

    def __init__(
        self, settings: SettingRepository, unit_of_work: UnitOfWork, clock: Clock = utc_now
    ) -> None:
        self._settings = settings
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, user_id: UUID, changes: Sequence[SettingChange]) -> SettingsDto:
        switches = switches_to_store(changes)
        if switches:
            await self._settings.save_switches(user_id, switches, updated_at=self._clock())
            await self._unit_of_work.commit()
        stored = await self._settings.list_switches(user_id)
        return to_settings_dto(stored)
