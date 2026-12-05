import logging
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_membership import EventMembershipReader, ViewerRelation
from app.modules.plans.domain.enums import ReminderStatus
from app.modules.plans.domain.interfaces.repositories import (
    PlanItemRepository,
    PlanReminderRepository,
)

logger = logging.getLogger(__name__)


class CancelUserRemindersUseCase:
    """`participations.participation.ended` → cancel the user's scheduled reminders of the event
    (BRQ-08 A4, AC6; `plans.md` §3, §6.2).

    The clock is read once. Order: the event's plans lock (D-PLN-36); the live relation from
    `EventMembershipReader`: a user who is going again (left and joined again, the join's
    reminders already written) keeps them (D-PLN-43); then the scheduled rows (locked) are
    cancelled. Already queued jobs are not cancelled: they no-op at fire time.
    """

    def __init__(
        self,
        items: PlanItemRepository,
        reminders: PlanReminderRepository,
        memberships: EventMembershipReader,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._items = items
        self._reminders = reminders
        self._memberships = memberships
        self._clock = clock

    async def execute(self, user_id: UUID, event_id: UUID) -> int:
        now = self._clock()
        await self._items.lock_event_items(event_id)
        if await self._memberships.get_viewer_relation(event_id, user_id) is ViewerRelation.GOING:
            logger.info("plans_reminders_kept reason=going event_id=%s", event_id)
            return 0
        rows = await self._reminders.list_by_user_event(user_id, event_id, for_update=True)
        return await self._reminders.cancel(
            [row.id for row in rows if row.status is ReminderStatus.SCHEDULED], now
        )
