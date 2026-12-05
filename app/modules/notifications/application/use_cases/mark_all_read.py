from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.notifications.domain.interfaces.repositories import (
    NotificationRepository,
    UnitOfWork,
)


class MarkAllReadUseCase:
    """`notifications_mark_all_read` (BRQ-10 S3 step 2, R6; BRQ-12 S6).

    Marks every unread item of the caller read, N9 included (Decision D-20), and returns the
    badge after the commit, which is 0 unless an item was created in between."""

    def __init__(
        self,
        notifications: NotificationRepository,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._notifications = notifications
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, user_id: UUID) -> int:
        now = self._clock()
        await self._notifications.mark_all_read(user_id, now=now)
        await self._unit_of_work.commit()
        return await self._notifications.count_unread_in_badge(user_id, now=now)
