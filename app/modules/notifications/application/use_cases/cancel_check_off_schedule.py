import logging
from uuid import UUID

from app.common.clock import Clock
from app.modules.notifications.domain.interfaces.repositories import CheckOffScheduleRepository

logger = logging.getLogger(__name__)


class CancelCheckOffScheduleUseCase:
    """Cancels the N15 schedule of a cancelled event (BRQ-10 A11; `_lifecycle.md` T8). Runs on
    the caller's session; never commits."""

    def __init__(self, schedules: CheckOffScheduleRepository, clock: Clock) -> None:
        self._schedules = schedules
        self._clock = clock

    async def execute(self, *, event_id: UUID) -> None:
        await self._schedules.cancel(event_id, now=self._clock())
        logger.info("notifications_check_off_cancelled event_id=%s", event_id)
