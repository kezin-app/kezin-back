from datetime import datetime
from uuid import UUID

from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.modules.invitations.application.jobs import EXPIRE_LINKS_AT_START_JOB_NAME as JOB_NAME


class RequestLinkExpiryUseCase:
    """`events.event.published` and `events.event.changed` of a Private Event → request the expiry
    job at the (new) start. The queueing lock keeps one queued request per event and start, so a
    resume or a repeated delivery adds none; a changed start adds a request and the old run is a
    no-op at fire time."""

    def __init__(self, outbox: EventOutbox) -> None:
        self._outbox = outbox

    async def execute(self, event_id: UUID, start_at: datetime) -> None:
        await self._outbox.request_job(
            JobRequest(
                job_name=JOB_NAME,
                args={"event_id": str(event_id), "start_at": start_at.isoformat()},
                schedule_at=start_at,
                queueing_lock=f"{JOB_NAME}:{event_id}:{start_at.isoformat()}",
            )
        )
