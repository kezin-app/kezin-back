import logging
from datetime import datetime
from uuid import UUID

from app.common.clock import Clock
from app.modules.notifications.domain.interfaces.repositories import CheckOffScheduleRepository

logger = logging.getLogger(__name__)


class ArmCheckOffScheduleUseCase:
    """Upserts the N15 schedule of an event at its current end (BRQ-10 S4 step 1, R9;
    `_lifecycle.md` T1, T4, T7): on a first publication, on a resume and when the event changed.
    Idempotent. The fire-time job re-reads the event, so a schedule of an event that is not
    published yet or any more is harmless. Runs on the caller's session; never commits."""

    def __init__(self, schedules: CheckOffScheduleRepository, clock: Clock) -> None:
        self._schedules = schedules
        self._clock = clock

    async def execute(self, *, event_id: UUID, organizer_id: UUID, end_at: datetime) -> None:
        await self._schedules.arm(
            event_id, organizer_id=organizer_id, fire_at=end_at, now=self._clock()
        )
        logger.info("notifications_check_off_armed event_id=%s", event_id)
