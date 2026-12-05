import logging

from app.common.clock import Clock
from app.modules.notifications.domain.interfaces.repositories import NotificationRepository

logger = logging.getLogger(__name__)


class PurgeExpiredNotificationsUseCase:
    """`notifications.purge_expired` (`notifications.md` §7; BRQ-10 R6, AC10): deletes items
    past their 30 days and, by cascade, their deliveries."""

    def __init__(self, notifications: NotificationRepository, clock: Clock) -> None:
        self._notifications = notifications
        self._clock = clock

    async def execute(self) -> int:
        deleted = await self._notifications.delete_expired(self._clock())
        logger.info("notifications_expired_purged count=%d", deleted)
        return deleted
