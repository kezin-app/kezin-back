from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.notifications.domain.interfaces.repositories import NotificationRepository


class GetUnreadCountUseCase:
    """`notifications_get_unread_count` (BRQ-10 S1, S3, R6, R10, AC9, AC17; BRQ-12 S5, AC16).

    The exact number of the caller's unread live items without N9 chat items; the client shows
    "99+" above 99. Read only."""

    def __init__(self, notifications: NotificationRepository, clock: Clock = utc_now) -> None:
        self._notifications = notifications
        self._clock = clock

    async def execute(self, user_id: UUID) -> int:
        return await self._notifications.count_unread_in_badge(user_id, now=self._clock())
