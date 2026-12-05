from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.modules.analytics.domain.exceptions import AnalyticsEventFactsMissingError
from app.modules.analytics.domain.interfaces.repositories import DailyCounterRepository
from app.modules.analytics.domain.rules.attend_counter import attend_counter_key


class CountAttendOnRecordCreatedUseCase:
    """`attendances.record.created`: a participant record adds 1 to `attend` (BRQ-14 R13, A11,
    AC14; Q-ANALYTICS-1). The Organizer's automatic record (`is_author`) is not counted. The
    person is never known here: the subscriber passes the event id and `is_author` only.

    Order: clock once → stop for an author record → `EventReader.get_event` (raises
    `AnalyticsEventFactsMissingError` when the event is unknown) → one upsert. The worker commits
    with the inbox row.
    """

    def __init__(
        self, counters: DailyCounterRepository, events: EventReader, clock: Clock = utc_now
    ) -> None:
        self._counters = counters
        self._events = events
        self._clock = clock

    async def execute(self, event_id: UUID, *, is_author: bool) -> bool:
        """True when `attend` was incremented."""
        now = self._clock()
        if is_author:
            return False
        facts = await self._events.get_event(event_id)
        if facts is None:
            raise AnalyticsEventFactsMissingError(event_id)
        key = attend_counter_key(
            start_at=facts.start_at, category_id=facts.category_id, event_type=facts.type
        )
        await self._counters.add(key, 1, now=now)
        return True
