import logging
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.modules.plans.domain.interfaces.repositories import PlanItemRepository

logger = logging.getLogger(__name__)


class RefreshEventTimesUseCase:
    """`events.event.changed` → refresh `start_at` and `end_at` of every item of the event, for
    display and sorting (BRQ-08 A6; `plans.md` §2, §6.2; AD-16 T3).

    The times are re-read from `EventReader.get_event`, never taken from the payload `new` copy,
    and only rows whose times differ are written, so a change of other fields writes nothing.
    Reminders are re-requested by their own subscriber (story 18-5).
    """

    def __init__(
        self, items: PlanItemRepository, events: EventReader, *, clock: Clock = utc_now
    ) -> None:
        self._items = items
        self._events = events
        self._clock = clock

    async def execute(self, event_id: UUID) -> int:
        await self._items.lock_event_items(event_id)
        facts = await self._events.get_event(event_id)
        if facts is None:
            logger.info("plans_times_refresh_skipped reason=no_event event_id=%s", event_id)
            return 0
        return await self._items.refresh_times_by_event(
            event_id, facts.start_at, facts.end_at, self._clock()
        )
