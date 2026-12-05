"""Jobs plans requests through the outbox and the events it emits (`plans.md` §6.1, §7; AD-5).

Story 18-5 requests `plans.send_reminder`; story 18-6 declares its `JobDefinition` (handler and
the fire-time re-check), the sweep and the emitted `plans.reminder.due` (D-PLN-40). The event
name and version are the ones notifications consumes: `app/common/contracts/plans_events.py`
keeps the constants and a unit test compares them (D-PLN-50).
"""

from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from app.common.contracts.plans_events import REMINDER_DUE, REMINDER_DUE_VERSION
from app.common.events.envelope import DomainEvent, EventDefinition
from app.common.events.jobs import JobRequest
from app.modules.plans.domain.entities import PlanReminder

SEND_REMINDER_JOB_NAME: Final = "plans.send_reminder"


def send_reminder_request(reminder_id: UUID, fire_at: datetime) -> JobRequest:
    """The run of one reminder at `fire_at`. The lock names the time, so a moved reminder queues
    a new run and the run of the old time is a no-op at fire time; a request equal to one still
    queued is dropped (`plans.md` §7). The time is written in UTC, so one instant gives one
    lock."""
    lock_time = fire_at.astimezone(UTC).isoformat()
    return JobRequest(
        job_name=SEND_REMINDER_JOB_NAME,
        args={"reminder_id": reminder_id, "fire_at": fire_at},
        schedule_at=fire_at,
        queueing_lock=f"{SEND_REMINDER_JOB_NAME}:{reminder_id}:{lock_time}",
    )


# Story 18-6: the send job, the sweep and `plans.reminder.due`.

SWEEP_REMINDERS_JOB_NAME: Final = "plans.sweep_reminders"

PLANS_EVENTS: Final = (EventDefinition(REMINDER_DUE, REMINDER_DUE_VERSION),)


def reminder_due_event(reminder: PlanReminder) -> DomainEvent:
    """`plans.reminder.due` v1: a reminder passed its fire-time re-check (`_events.md`). Ids,
    the kind and the time only, never an address or a phone (BRQ-08 R5, 4.9). Consumed by
    notifications: r24 renders N6, r2 renders N7."""
    return DomainEvent(
        name=REMINDER_DUE,
        version=REMINDER_DUE_VERSION,
        aggregate_id=reminder.id,
        payload={
            "reminder_id": reminder.id,
            "user_id": reminder.user_id,
            "event_id": reminder.event_id,
            "kind": reminder.kind.value,
            "fire_at": reminder.fire_at,
        },
    )
