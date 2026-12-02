import logging
from uuid import UUID

from app.common.exceptions.base import ApplicationError
from app.modules.media.domain.entities import MediaRecord
from app.modules.media.domain.enums import ImagePurpose, MediaVisibility
from app.modules.media.domain.interfaces.integrations import CdnPurger, MediaFileStorage
from app.modules.media.domain.interfaces.repositories import MediaObjectRepository, UnitOfWork
from app.modules.media.domain.rules.moderation_targets import RESTORE, RESTRICT
from app.modules.media.domain.rules.storage_keys import (
    content_type_of_key,
    is_under_prefix,
    new_unique_name,
    public_key,
    restricted_key,
)
from app.modules.media.domain.rules.upload_limits import MAX_IMAGE_BYTES, is_public_purpose

logger = logging.getLogger(__name__)


class MoveMediaFileUseCase:
    """The internal job `media.restrict_file` (BRQ-11 AC10, AC11; BRQ-13 A18; media.md §7).

    Mode `restrict`: move a hidden or removed public image to `restricted/{media_id}` and purge
    its CDN path. Mode `restore`: put a visible image back under a fresh unguessable public key.
    The job re-reads the visibility at fire time (AD-5) and does nothing when it changed again,
    when the file is gone or already where it belongs. The row is locked, so a second delivery
    waits. Order for `restrict`: copy to the restricted key (skipped when it exists), delete the
    public object, purge its path, point the row at the restricted key, commit; a failure at
    any step is retried by the job and finishes the same way. For `restore` the public file is
    written first, the row updated and committed, then the restricted object deleted.
    """

    def __init__(
        self,
        repository: MediaObjectRepository,
        files: MediaFileStorage,
        purger: CdnPurger,
        unit_of_work: UnitOfWork,
        *,
        public_prefix: str,
        restricted_prefix: str,
    ) -> None:
        self._repository = repository
        self._files = files
        self._purger = purger
        self._unit_of_work = unit_of_work
        self._public_prefix = public_prefix
        self._restricted_prefix = restricted_prefix

    async def execute(self, media_id: UUID, mode: str) -> bool:
        record = await self._repository.get_for_update(media_id)
        if (
            record is None
            or record.file_deleted_at is not None
            or record.object_key is None
            or not is_public_purpose(record.purpose)
        ):
            return False
        if mode == RESTRICT:
            if record.visibility is MediaVisibility.VISIBLE or not is_under_prefix(
                record.object_key, self._public_prefix
            ):
                return False
            await self._restrict(media_id, record.object_key, _content_type(record))
            return True
        if mode == RESTORE:
            if record.visibility is not MediaVisibility.VISIBLE or not is_under_prefix(
                record.object_key, self._restricted_prefix
            ):
                return False
            await self._restore(media_id, record.object_key, record.purpose, _content_type(record))
            return True
        raise ValueError(f"unknown restrict_file mode {mode!r}")

    async def _restrict(self, media_id: UUID, source: str, content_type: str) -> None:
        target = restricted_key(self._restricted_prefix, media_id)
        if await self._files.size_of(target) is None:
            body = await self._files.read(source, MAX_IMAGE_BYTES + 1)
            await self._files.write(target, body, content_type)
        await self._files.delete(source)
        await self._purger.purge(source)
        await self._repository.set_object_key(media_id, target)
        await self._unit_of_work.commit()

    async def _restore(
        self, media_id: UUID, source: str, purpose: ImagePurpose, content_type: str
    ) -> None:
        target = public_key(self._public_prefix, purpose, new_unique_name(), content_type)
        body = await self._files.read(source, MAX_IMAGE_BYTES + 1)
        await self._files.write(target, body, content_type)
        await self._repository.set_object_key(media_id, target)
        await self._unit_of_work.commit()
        try:
            await self._files.delete(source)
        except ApplicationError:
            logger.warning("media_file_delete_failed")


def _content_type(record: MediaRecord) -> str:
    assert record.object_key is not None
    return record.stored_content_type or content_type_of_key(record.object_key)
