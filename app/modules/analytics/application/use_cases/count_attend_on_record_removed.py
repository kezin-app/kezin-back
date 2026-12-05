import logging
from enum import StrEnum
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.modules.analytics.domain.exceptions import AnalyticsEventFactsMissingError
from app.modules.analytics.domain.interfaces.repositories import DailyCounterRepository
from app.modules.analytics.domain.rules.attend_counter import attend_counter_key

logger = logging.getLogger(__name__)


class AttendRemoval(StrEnum):
    SUBTRACTED = "subtracted"
    AUTHOR_SKIPPED = "author_skipped"
    CLAMPED = "clamped"  # the counter was already 0 (or missing); left unchanged


class CountAttendOnRecordRemovedUseCase:
    """`attendances.record.removed`: a removed participant record subtracts 1 from `attend` of
    the event's start day (BRQ-14 A11). The counter never goes below zero: when it would, it is
    left unchanged and a WARNING names the event and the day, never a person
    (analytics-design.md, attend counter).

    Order: clock once → stop for an author record → `EventReader.get_event` (raises
    `AnalyticsEventFactsMissingError` when the event is unknown) → one conditional update. The
    worker commits with the inbox row.
    """

    def __init__(
        self, counters: DailyCounterRepository, events: EventReader, clock: Clock = utc_now
    ) -> None:
        self._counters = counters
        self._events = events
        self._clock = clock

    async def execute(self, event_id: UUID, *, is_author: bool) -> AttendRemoval:
        now = self._clock()
        if is_author:
            return AttendRemoval.AUTHOR_SKIPPED
        facts = await self._events.get_event(event_id)
        if facts is None:
            raise AnalyticsEventFactsMissingError(event_id)
        key = attend_counter_key(
            start_at=facts.start_at, category_id=facts.category_id, event_type=facts.type
        )
        if await self._counters.subtract_if_possible(key, 1, now=now):
            return AttendRemoval.SUBTRACTED
        logger.warning("analytics_attend_below_zero event_id=%s day=%s", event_id, key.day)
        return AttendRemoval.CLAMPED
