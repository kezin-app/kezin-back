import logging
from datetime import datetime
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader, ViewerRelation
from app.common.events.outbox import EventOutbox
from app.modules.plans.domain.entities import PlanReminder
from app.modules.plans.domain.enums import ReminderStatus
from app.modules.plans.domain.events import reminder_due_event
from app.modules.plans.domain.interfaces.repositories import PlanReminderRepository
from app.modules.plans.domain.rules.reminders import FireCheck, check_event_fire

logger = logging.getLogger(__name__)


class SendReminderUseCase:
    """`plans.send_reminder` and each due row of `plans.sweep_reminders`: the fire-time re-check
    of one reminder (`plans.md` §7; `_lifecycle.md`; AD-16; BRQ-08 S2 steps 1-2, A6, AC5, AC7).

    The clock is read once. Order: the reminder row, locked, so a concurrent reschedule or a
    second run waits and then sees it sent (D-PLN-51); it must be `scheduled` at exactly the
    run's `fire_at` (a moved reminder has a newer run); then `EventReader.get_event`: the event is
    published and its current start minus the kind's offset is that time; then
    `EventMembershipReader.get_viewer_relation`: the user is still going. Any mismatch is a no-op
    that leaves the row as it is: a frozen event's reminder stays `scheduled` for the resume
    (`_lifecycle.md` T5, T7). When every check holds, `plans.reminder.due` is emitted and the row
    set `sent` in the same transaction. The caller owns the transaction.
    """

    def __init__(
        self,
        reminders: PlanReminderRepository,
        events: EventReader,
        memberships: EventMembershipReader,
        outbox: EventOutbox,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._reminders = reminders
        self._events = events
        self._memberships = memberships
        self._outbox = outbox
        self._clock = clock

    async def execute(self, reminder_id: UUID, fire_at: datetime) -> FireCheck:
        now = self._clock()
        reminder = await self._reminders.get(reminder_id, for_update=True)
        check = (
            FireCheck.NOT_SCHEDULED if reminder is None else await self._check(reminder, fire_at)
        )
        if reminder is None or check is not FireCheck.DUE:
            logger.info("plans_reminder_not_sent reason=%s reminder_id=%s", check, reminder_id)
            return check
        await self._outbox.emit(reminder_due_event(reminder))
        await self._reminders.mark_sent(reminder_id, now)
        logger.info("plans_reminder_sent kind=%s reminder_id=%s", reminder.kind, reminder_id)
        return FireCheck.DUE

    async def _check(self, reminder: PlanReminder, fire_at: datetime) -> FireCheck:
        if reminder.status is not ReminderStatus.SCHEDULED:
            return FireCheck.NOT_SCHEDULED
        if reminder.fire_at != fire_at:
            return FireCheck.MOVED
        facts = await self._events.get_event(reminder.event_id)
        if facts is None:
            return FireCheck.NO_EVENT
        check = check_event_fire(
            reminder.kind, reminder.fire_at, state=facts.state, start_at=facts.start_at
        )
        if check is not FireCheck.DUE:
            return check
        relation = await self._memberships.get_viewer_relation(reminder.event_id, reminder.user_id)
        if relation is not ViewerRelation.GOING:
            return FireCheck.NOT_GOING
        return FireCheck.DUE
