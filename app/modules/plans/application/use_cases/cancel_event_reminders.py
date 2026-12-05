from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.plans.domain.interfaces.repositories import (
    PlanItemRepository,
    PlanReminderRepository,
)


class CancelEventRemindersUseCase:
    """`events.event.cancelled` → cancel every scheduled reminder of the event (BRQ-08 A3;
    `plans.md` §3, §6.2; `_lifecycle.md` T8; AD-16).

    The clock is read once. Order: the event's plans lock (D-PLN-36), so a join or a change of
    the same event handled at the same time either ran before (its rows are cancelled here) or
    runs after and finds the event cancelled in `EventReader`; then one update of the scheduled
    rows. `cancelled_at` of a reminder is when plans cancelled it.
    """

    def __init__(
        self,
        items: PlanItemRepository,
        reminders: PlanReminderRepository,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._items = items
        self._reminders = reminders
        self._clock = clock

    async def execute(self, event_id: UUID) -> int:
        now = self._clock()
        await self._items.lock_event_items(event_id)
        return await self._reminders.cancel_by_event(event_id, now)
