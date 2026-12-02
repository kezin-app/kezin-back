from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.modules.media.application.dto import RestoreMedia
from app.modules.media.domain.enums import MediaVisibility
from app.modules.media.domain.events import media_restored_event
from app.modules.media.domain.interfaces.repositories import MediaObjectRepository
from app.modules.media.domain.rules.moderation_targets import RESTORE, RESTRICT_FILE_JOB_NAME


class RestoreMediaUseCase:
    """`reports.moderation_action.reverted` on an image (BRQ-11 A12, AC11).

    Only the reversal of the action that hid the object restores it: `visibility` becomes
    `visible`, the hidden columns are cleared, `media.media.restored` is emitted and the
    `media.restrict_file` job (mode `restore`) puts the file back under the public prefix, all in
    the delivery's transaction. `retain_until` is kept (a retention set for another reason must
    not be shortened). Any other state or another action id changes nothing.
    """

    def __init__(self, repository: MediaObjectRepository, outbox: EventOutbox) -> None:
        self._repository = repository
        self._outbox = outbox

    async def execute(self, command: RestoreMedia) -> bool:
        record = await self._repository.get_for_update(command.media_id)
        if (
            record is None
            or record.visibility is not MediaVisibility.HIDDEN
            or record.hidden_by_action_id != command.reverted_action_id
        ):
            return False
        await self._repository.mark_visible(command.media_id)
        await self._outbox.emit(
            media_restored_event(
                record.id, record.owner_user_id, record.purpose, command.occurred_at
            )
        )
        await self._outbox.request_job(
            JobRequest(
                job_name=RESTRICT_FILE_JOB_NAME,
                args={"media_id": str(record.id), "mode": RESTORE},
                queueing_lock=f"{RESTRICT_FILE_JOB_NAME}:{record.id}:{command.reverted_action_id}:restore",
            )
        )
        return True
