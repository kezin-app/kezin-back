from datetime import datetime
from uuid import UUID

from app.modules.media.domain.interfaces.integrations import MediaFileStorage
from app.modules.media.domain.interfaces.repositories import (
    MediaObjectRepository,
    MediaPurgeRepository,
)


class PurgeRemovedUseCase:
    """One item of `media.purge_removed` (BRQ-11 R10; BRQ-13 A18): a `removed` image, or a hidden
    one whose retention ended, that no one attaches. The row is locked and the predicate is read
    again for it. The files go first and a failed delete raises."""

    def __init__(
        self,
        objects: MediaObjectRepository,
        purge: MediaPurgeRepository,
        files: MediaFileStorage,
    ) -> None:
        self._objects = objects
        self._purge = purge
        self._files = files

    async def execute(self, media_id: UUID, now: datetime) -> bool:
        record = await self._objects.get_for_update(media_id)
        if record is None or not await self._purge.find_removed(now, 1, media_id):
            return False
        for key in (record.object_key, record.staging_key):
            if key:
                await self._files.delete(key)
        await self._objects.mark_file_deleted(media_id, now)
        return True
