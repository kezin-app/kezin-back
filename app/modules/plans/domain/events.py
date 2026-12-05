"""Jobs plans requests through the outbox (`plans.md` §7; AD-5).

Story 18-5 requests `plans.send_reminder`; story 18-6 declares its `JobDefinition` (handler and
the fire-time re-check), the sweep and the emitted `plans.reminder.due` (D-PLN-40).
"""

from datetime import UTC, datetime
from typing import Final
from uuid import UUID

from app.common.events.jobs import JobRequest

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
