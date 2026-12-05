from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.notifications.domain.exceptions import NotificationNotFoundError
from app.modules.notifications.domain.interfaces.repositories import (
    NotificationRepository,
    UnitOfWork,
)


class MarkNotificationReadUseCase:
    """`notifications_mark_notification_read` (BRQ-10 S3, AC9; BRQ-12 S6).

    Marks one live item of the caller read and returns the new badge. Idempotent: an item
    already read keeps its first `read_at`. An id that is not a live item of the caller
    (unknown, another user's, expired or dropped) is `NOTIFICATION_NOT_FOUND`."""

    def __init__(
        self,
        notifications: NotificationRepository,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._notifications = notifications
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, user_id: UUID, notification_id: UUID) -> int:
        now = self._clock()
        if not await self._notifications.mark_read(user_id, notification_id, now=now):
            raise NotificationNotFoundError()
        await self._unit_of_work.commit()
        return await self._notifications.count_unread_in_badge(user_id, now=now)
