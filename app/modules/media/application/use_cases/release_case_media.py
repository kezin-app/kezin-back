from collections.abc import Collection
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.media.domain.interfaces.repositories import MediaAttachmentRepository

REPORTS_MODULE = "reports"


class ReleaseCaseMediaUseCase:
    """`reports.case.purged` (BRQ-11 R9): the retention of closed cases ended. Releases the
    attachments reports holds on the retained evidence and snapshot images and clears their
    `retain_until`. Files are deleted only by the normal purge jobs. Locks the rows in ascending
    id order; unknown ids are skipped; repeating it changes nothing.
    """

    def __init__(self, repository: MediaAttachmentRepository, clock: Clock = utc_now) -> None:
        self._repository = repository
        self._clock = clock

    async def execute(self, media_ids: Collection[UUID]) -> int:
        locked = [record.id for record in await self._repository.lock_media(media_ids)]
        await self._repository.release_module(locked, REPORTS_MODULE, self._clock())
        return await self._repository.clear_retention(locked)
