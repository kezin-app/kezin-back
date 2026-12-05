import logging
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.modules.analytics.domain.exceptions import (
    AnalyticsEventFactsMissingError,
    AttendCounterNotYetVisibleError,
)
from app.modules.analytics.domain.interfaces.repositories import DailyCounterRepository
from app.modules.analytics.domain.rules.attend_counter import attend_counter_key

logger = logging.getLogger(__name__)


class CountAttendOnRecordRemovedUseCase:
    """`attendances.record.removed`: a removed participant record subtracts 1 from `attend` of
    the event's start day (BRQ-14 A11). The counter never goes below zero. When there is nothing
    to subtract, the record's `record.created` has not been applied yet (another subscriber, so
    no delivery order between the two): the use case logs a WARNING naming the event and the
    day, never a person, and raises `AttendCounterNotYetVisibleError` so the delivery is retried
    after the creation (D-ANL-3-2).

    Order: stop for an author record → clock once → `EventReader.get_event` (raises
    `AnalyticsEventFactsMissingError` when the event is unknown) → one conditional update. The
    worker commits with the inbox row.
    """

    def __init__(
        self, counters: DailyCounterRepository, events: EventReader, clock: Clock = utc_now
    ) -> None:
        self._counters = counters
        self._events = events
        self._clock = clock

    async def execute(self, event_id: UUID, *, is_author: bool) -> bool:
        """True when `attend` was decremented; False for the Organizer's record."""
        if is_author:
            return False
        now = self._clock()
        facts = await self._events.get_event(event_id)
        if facts is None:
            raise AnalyticsEventFactsMissingError(event_id)
        key = attend_counter_key(
            start_at=facts.start_at, category_id=facts.category_id, event_type=facts.type
        )
        if await self._counters.subtract_if_possible(key, 1, now=now):
            return True
        logger.warning("analytics_attend_not_yet_counted event_id=%s day=%s", event_id, key.day)
        raise AttendCounterNotYetVisibleError(event_id)
