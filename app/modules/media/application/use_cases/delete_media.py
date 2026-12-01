import logging
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.exceptions.base import ApplicationError
from app.modules.media.domain.exceptions import MediaInUseError, MediaNotFoundError
from app.modules.media.domain.interfaces.integrations import MediaFileStorage
from app.modules.media.domain.interfaces.repositories import (
    MediaAttachmentRepository,
    MediaObjectRepository,
    UnitOfWork,
)

logger = logging.getLogger(__name__)


class DeleteMediaUseCase:
    """`media_delete_media` (media.yaml; BRQ-02 S9, A14).

    Discards an own object that nothing uses: no active attachment and no retention in the
    future (409 `MEDIA_IN_USE` otherwise; an attached image is removed through its owner's
    operation). Another user's object, an unknown id and an already discarded file are 404
    `MEDIA_NOT_FOUND`. Order: lock the row, check, record `file_deleted_at`, commit, then delete
    the files; a failed file delete leaves the files for the purge job and does not fail the
    request. The row stays so the id keeps answering 404. One clock read per request.
    """

    def __init__(
        self,
        repository: MediaObjectRepository,
        attachments: MediaAttachmentRepository,
        files: MediaFileStorage,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._repository = repository
        self._attachments = attachments
        self._files = files
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, *, media_id: UUID, user_id: UUID) -> None:
        now = self._clock()
        record = await self._repository.get_owned_for_update(media_id, user_id)
        if record is None or record.file_deleted_at is not None:
            raise MediaNotFoundError
        if await self._attachments.has_active_attachment(media_id) or (
            record.retain_until is not None and record.retain_until > now
        ):
            raise MediaInUseError
        await self._repository.mark_file_deleted(media_id, now)
        await self._unit_of_work.commit()
        for key in (record.object_key, record.staging_key):
            if key:
                await self._delete_quietly(key)

    async def _delete_quietly(self, key: str) -> None:
        try:
            await self._files.delete(key)
        except ApplicationError:
            logger.warning("media_file_delete_failed")
