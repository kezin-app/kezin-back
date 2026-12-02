import logging

from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.modules.media.application.dto import HideMedia
from app.modules.media.domain.enums import MediaVisibility
from app.modules.media.domain.events import media_hidden_event
from app.modules.media.domain.interfaces.repositories import MediaObjectRepository
from app.modules.media.domain.rules.moderation_targets import RESTRICT, RESTRICT_FILE_JOB_NAME

logger = logging.getLogger(__name__)


class HideMediaUseCase:
    """`reports.moderation_action.applied` on an image (BRQ-11 A12, R10, AC10, AC11; BRQ-13 A18;
    adversary F11).

    Media alone owns visibility. Locks the object, sets `hidden` with `hidden_at`,
    `hidden_by_action_id` and `retain_until` from `appeal_until` (never shortened), emits
    `media.media.hidden` and requests the `media.restrict_file` job, all in the delivery's
    transaction: readers omit the image from the next read on, and the file move and CDN purge
    follow within the one-minute budget. An unknown object, one that is not `visible` (a
    redelivery or a second hide) changes nothing and emits nothing.
    """

    def __init__(self, repository: MediaObjectRepository, outbox: EventOutbox) -> None:
        self._repository = repository
        self._outbox = outbox

    async def execute(self, command: HideMedia) -> bool:
        record = await self._repository.get_for_update(command.media_id)
        if record is None or record.visibility is not MediaVisibility.VISIBLE:
            return False
        await self._repository.mark_hidden(
            command.media_id,
            action_id=command.action_id,
            hidden_at=command.occurred_at,
            retain_until=command.appeal_until,
        )
        await self._outbox.emit(
            media_hidden_event(
                record.id,
                record.owner_user_id,
                record.purpose,
                command.action_id,
                command.occurred_at,
            )
        )
        await self._outbox.request_job(
            JobRequest(
                job_name=RESTRICT_FILE_JOB_NAME,
                args={"media_id": str(record.id), "mode": RESTRICT},
                queueing_lock=f"{RESTRICT_FILE_JOB_NAME}:{record.id}:{command.action_id}",
            )
        )
        return True
