from datetime import UTC, datetime
from uuid import UUID

from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.modules.attendances.application.jobs import (
    CREATE_AUTHOR_RECORD_JOB_NAME,
    EVALUATE_RECORDING_JOB_NAME,
)
from app.modules.attendances.domain.rules.recording_schedule import author_record_at, evaluation_at


async def request_lifecycle_jobs(
    outbox: EventOutbox, event_id: UUID, *, start_at: datetime, end_at: datetime
) -> None:
    """Requests the author-record job at the start and the evaluation at end + 24 h, in the
    caller's transaction (attendances.md §7, AD-5). The queueing lock carries the scheduled
    time, so a repeated request for the same times is dropped while one is queued, and a new
    time is a new request; the run for an old time is a no-op at fire time (AD-16)."""
    start = start_at.astimezone(UTC).isoformat()
    end = end_at.astimezone(UTC).isoformat()
    await outbox.request_job(
        JobRequest(
            job_name=CREATE_AUTHOR_RECORD_JOB_NAME,
            args={"event_id": str(event_id), "start_at": start},
            schedule_at=author_record_at(start_at),
            queueing_lock=f"{CREATE_AUTHOR_RECORD_JOB_NAME}:{event_id}:{start}",
        )
    )
    await outbox.request_job(
        JobRequest(
            job_name=EVALUATE_RECORDING_JOB_NAME,
            args={"event_id": str(event_id), "end_at": end},
            schedule_at=evaluation_at(end_at),
            queueing_lock=f"{EVALUATE_RECORDING_JOB_NAME}:{event_id}:{end}",
        )
    )
