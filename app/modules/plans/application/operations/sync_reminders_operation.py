from datetime import datetime
from uuid import UUID, uuid4

from app.common.events.outbox import EventOutbox
from app.modules.plans.domain.entities import PlanReminder
from app.modules.plans.domain.enums import ReminderStatus
from app.modules.plans.domain.events import send_reminder_request
from app.modules.plans.domain.interfaces.repositories import PlanReminderRepository
from app.modules.plans.domain.rules.reminders import ReminderChange, plan_reminders


async def sync_reminders(
    reminders: PlanReminderRepository,
    outbox: EventOutbox,
    user_id: UUID,
    event_id: UUID,
    start_at: datetime,
    now: datetime,
    *,
    rerequest: bool = False,
) -> tuple[ReminderChange, ...]:
    """Bring the r24 and r2 reminders of one going user in line with the event start read from
    `EventReader` (BRQ-08 R3, A5, A6, AC7; `plans.md` §2, §3, §7).

    Write order: the user's reminder rows of the event (locked), then their writes (create,
    move or cancel, by the rules of `domain/rules/reminders.py`), then one
    `plans.send_reminder` request per created or moved reminder (`schedule_at = fire_at`, a lock
    naming the time). With `rerequest` (a resumed event, `_lifecycle.md` T7) a reminder whose
    time did not change is requested again: its earlier run may have been a no-op while the
    event was frozen, and a request equal to a run still queued is dropped.

    The caller holds the event's plans lock, has checked that the user is going and is not the
    Organizer, and passes `now`, read once. It owns the transaction; nothing is committed here.
    """
    rows = await reminders.list_by_user_event(user_id, event_id, for_update=True)
    plans = plan_reminders(rows, start_at, now)
    requests = []
    cancelled = []
    for plan in plans:
        if plan.change is ReminderChange.CREATE:
            reminder = PlanReminder(
                id=uuid4(),
                user_id=user_id,
                event_id=event_id,
                kind=plan.kind,
                fire_at=plan.fire_at,
                status=ReminderStatus.SCHEDULED,
                job_id=None,
                rescheduled_at=None,
                sent_at=None,
                cancelled_at=None,
                created_at=now,
            )
            await reminders.add(reminder)
            requests.append(send_reminder_request(reminder.id, plan.fire_at))
        elif plan.change is ReminderChange.RESCHEDULE and plan.reminder is not None:
            await reminders.reschedule(plan.reminder.id, plan.fire_at, now)
            requests.append(send_reminder_request(plan.reminder.id, plan.fire_at))
        elif plan.change is ReminderChange.CANCEL and plan.reminder is not None:
            cancelled.append(plan.reminder.id)
        elif plan.change is ReminderChange.KEEP and plan.reminder is not None and rerequest:
            requests.append(send_reminder_request(plan.reminder.id, plan.fire_at))
    await reminders.cancel(cancelled, now)
    for request in requests:
        await outbox.request_job(request)
    return tuple(plan.change for plan in plans)
