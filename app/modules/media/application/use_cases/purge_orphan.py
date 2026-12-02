from datetime import datetime
from uuid import UUID

from app.modules.media.domain.interfaces.integrations import MediaFileStorage
from app.modules.media.domain.interfaces.repositories import (
    MediaObjectRepository,
    MediaPurgeRepository,
)


class PurgeOrphanUseCase:
    """One item of `media.purge_orphans` (BRQ-02 A21, S9.5; BRQ-11 R10; D-24): a ready, visible
    image that no one attaches, whose orphan clock (the later of `ready_at` and the last release)
    is older than 24 hours and that is not retained or legally held. The row is locked (so a
    concurrent attach waits) and the predicate is read again for it. The files go first and a
    failed delete raises; the row keeps its `file_deleted_at` mark for the 404.
    """

    def __init__(
        self,
        objects: MediaObjectRepository,
        purge: MediaPurgeRepository,
        files: MediaFileStorage,
    ) -> None:
        self._objects = objects
        self._purge = purge
        self._files = files

    async def execute(self, media_id: UUID, now: datetime, orphan_before: datetime) -> bool:
        record = await self._objects.get_for_update(media_id)
        if record is None or not await self._purge.find_orphans(now, orphan_before, 1, media_id):
            return False
        for key in (record.object_key, record.staging_key):
            if key:
                await self._files.delete(key)
        await self._objects.mark_file_deleted(media_id, now)
        return True
