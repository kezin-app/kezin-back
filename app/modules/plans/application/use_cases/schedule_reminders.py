import logging
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader, ViewerRelation
from app.common.events.outbox import EventOutbox
from app.modules.plans.application.operations.sync_reminders_operation import sync_reminders
from app.modules.plans.domain.interfaces.repositories import (
    PlanItemRepository,
    PlanReminderRepository,
)

logger = logging.getLogger(__name__)


class ScheduleRemindersUseCase:
    """`participations.participation.joined` → schedule the r24 and r2 reminders of the user
    (BRQ-08 S2, A5, R3, AC5; `plans.md` §2, §6.2, §7).

    The clock is read once. Order: skip an erased user (AD-4 tombstone); take the event's plans
    lock (D-PLN-36), so the times read next are not overtaken by a change or cancellation of the
    same event; skip unless the user is going now (`EventMembershipReader`: a late delivery after
    a leave creates nothing, D-PLN-43); read the event from `EventReader` (never the payload
    `event_start_at`) and skip an unknown or cancelled event and the Organizer (D-18); then
    `sync_reminders`: rows, then their writes, then the job requests. A reminder whose `fire_at`
    has passed is not created (A5).
    """

    def __init__(
        self,
        items: PlanItemRepository,
        reminders: PlanReminderRepository,
        accounts: AccountReader,
        events: EventReader,
        memberships: EventMembershipReader,
        outbox: EventOutbox,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._items = items
        self._reminders = reminders
        self._accounts = accounts
        self._events = events
        self._memberships = memberships
        self._outbox = outbox
        self._clock = clock

    async def execute(self, user_id: UUID, event_id: UUID) -> bool:
        now = self._clock()
        if await self._accounts.filter_erased([user_id]):
            logger.info("plans_reminders_skipped reason=erased event_id=%s", event_id)
            return False
        await self._items.lock_event_items(event_id)
        if await self._memberships.get_viewer_relation(event_id, user_id) is not (
            ViewerRelation.GOING
        ):
            logger.info("plans_reminders_skipped reason=not_going event_id=%s", event_id)
            return False
        facts = await self._events.get_event(event_id)
        if facts is None or facts.state == "cancelled" or facts.cancelled_at is not None:
            logger.info("plans_reminders_skipped reason=no_event event_id=%s", event_id)
            return False
        if facts.organizer_id == user_id:
            return False
        await sync_reminders(self._reminders, self._outbox, user_id, event_id, facts.start_at, now)
        return True
