import logging
from datetime import datetime

from app.common.exceptions.base import ApplicationError
from app.modules.media.domain.entities import MediaRecord
from app.modules.media.domain.interfaces.integrations import MediaFileStorage
from app.modules.media.domain.interfaces.repositories import MediaObjectRepository

logger = logging.getLogger(__name__)


async def discard_media_files(
    repository: MediaObjectRepository,
    files: MediaFileStorage,
    record: MediaRecord,
    now: datetime,
) -> None:
    """Record `file_deleted_at` and delete the processed and the staging file. A failed file
    delete is logged and left to the purge jobs: the row already says the file is gone, so no
    reader serves it. The caller has locked the row and checked that nothing uses it."""
    await repository.mark_file_deleted(record.id, now)
    for key in (record.object_key, record.staging_key):
        if not key:
            continue
        try:
            await files.delete(key)
        except ApplicationError:
            logger.warning("media_file_delete_failed")
