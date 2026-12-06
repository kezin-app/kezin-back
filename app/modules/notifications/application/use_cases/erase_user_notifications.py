from uuid import UUID

from app.modules.notifications.application.dto import ErasedUserData
from app.modules.notifications.domain.interfaces.repositories import (
    NotificationRepository,
    PushTokenRepository,
    SettingRepository,
)


class EraseUserNotificationsUseCase:
    """`users.user.deleted` and `users.user.merged` (story 20-7; BRQ-10 4.7; `notifications.md`
    §2 "Account merge and erasure", §6.2): deletes the user's push tokens, settings and
    notifications (deliveries go with them); an erasure also deletes the N15 schedules of the
    user's events. Runs on the delivery's session; a later event for the user creates nothing
    (erasure tombstone in the creation pipeline)."""

    def __init__(
        self,
        tokens: PushTokenRepository,
        settings: SettingRepository,
        notifications: NotificationRepository,
    ) -> None:
        self._tokens = tokens
        self._settings = settings
        self._notifications = notifications

    async def execute(self, user_id: UUID, *, with_check_off_schedules: bool) -> ErasedUserData:
        schedules = (
            await self._notifications.delete_check_off_schedules(user_id)
            if with_check_off_schedules
            else 0
        )
        return ErasedUserData(
            push_tokens=await self._tokens.delete_for_user(user_id),
            settings=await self._settings.delete_for_user(user_id),
            notifications=await self._notifications.delete_for_user(user_id),
            check_off_schedules=schedules,
        )
