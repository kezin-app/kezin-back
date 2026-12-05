from datetime import datetime
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.plans.domain.interfaces.repositories import PlanItemRepository


class MarkEventCancelledUseCase:
    """`events.event.cancelled` → set `cancelled_at` on every item of the event, Organizer and
    participants alike (BRQ-08 A3; `plans.md` §6.2; AD-16 T8). The item stays: a cancelled event
    is shown in upcoming until its start, then in past (Q-PLANS-1). An item that already has a
    `cancelled_at` keeps it. Reminders are cancelled by their own subscriber (story 18-5).
    """

    def __init__(self, items: PlanItemRepository, *, clock: Clock = utc_now) -> None:
        self._items = items
        self._clock = clock

    async def execute(self, event_id: UUID, cancelled_at: datetime) -> int:
        await self._items.lock_event_items(event_id)
        return await self._items.mark_cancelled_by_event(event_id, cancelled_at, self._clock())
