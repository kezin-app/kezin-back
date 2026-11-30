from app.common.clock import Clock, utc_now
from app.modules.media.application.dto import ReleaseMediaHold
from app.modules.media.application.operations.discard_media_files_operation import (
    discard_media_files,
)
from app.modules.media.domain.enums import MediaVisibility
from app.modules.media.domain.interfaces.integrations import MediaFileStorage
from app.modules.media.domain.interfaces.repositories import (
    MediaAttachmentRepository,
    MediaObjectRepository,
)
from app.modules.media.domain.rules.legal_holds import is_hold_marker, is_retained


class ReleaseMediaHoldUseCase:
    """`users.legal_hold.released` for module media (BRQ-02 A8; adversary F9).

    For each released object (every object of the user when none is listed): clear the hold
    marker, then discard the file unless another module still attaches it, a retention of
    another origin is still in the future, or moderation holds it (a hidden or removed object is
    left to the normal purge jobs). Idempotent.
    """

    def __init__(
        self,
        objects: MediaObjectRepository,
        attachments: MediaAttachmentRepository,
        files: MediaFileStorage,
        clock: Clock = utc_now,
    ) -> None:
        self._objects = objects
        self._attachments = attachments
        self._files = files
        self._clock = clock

    async def execute(self, command: ReleaseMediaHold) -> int:
        now = self._clock()
        records = await self._objects.lock_owned(command.user_id)
        discarded = 0
        for record in records:
            if not command.all_media and record.id not in command.media_ids:
                continue
            if record.file_deleted_at is not None:
                continue
            await self._objects.release_hold([record.id])
            retain_until = None if is_hold_marker(record.retain_until) else record.retain_until
            if is_retained(retain_until, now) or record.visibility is not MediaVisibility.VISIBLE:
                continue
            if await self._attachments.has_active_attachment(record.id):
                continue
            await discard_media_files(self._objects, self._files, record, now)
            discarded += 1
        return discarded
