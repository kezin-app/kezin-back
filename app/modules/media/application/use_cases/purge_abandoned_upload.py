from datetime import datetime
from uuid import UUID

from app.modules.media.domain.interfaces.integrations import MediaFileStorage
from app.modules.media.domain.interfaces.repositories import (
    MediaObjectRepository,
    MediaPurgeRepository,
)


class PurgeAbandonedUploadUseCase:
    """One item of `media.purge_abandoned_uploads` (BRQ-02 A21; D-24): an `uploading` row older
    than the cutoff is deleted with its staging object. The row is locked and the predicate is
    read again for it, so a completion that raced the job wins and nothing is deleted. The file
    goes first and a failed delete raises, so the row stays and the next run retries."""

    def __init__(
        self,
        objects: MediaObjectRepository,
        purge: MediaPurgeRepository,
        files: MediaFileStorage,
    ) -> None:
        self._objects = objects
        self._purge = purge
        self._files = files

    async def execute(self, media_id: UUID, before: datetime) -> bool:
        record = await self._objects.get_for_update(media_id)
        if record is None or not await self._purge.find_abandoned(before, 1, media_id):
            return False
        await self._files.delete(record.staging_key)
        await self._purge.delete_row(media_id)
        return True
