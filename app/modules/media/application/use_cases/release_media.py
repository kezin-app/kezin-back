from collections.abc import Sequence
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.media.domain.interfaces.repositories import MediaAttachmentRepository


class ReleaseMediaUseCase:
    """`MediaAttachmentService.release` (`_ports.md`; BRQ-02 S9.5, A21).

    Sets `released_at` on the matching active attachments; unknown ids and attachments that are
    already released are skipped silently. No file is deleted: the orphan job decides, 24 hours
    after the later of `ready_at` and the last release, so a removed photo stays restorable. Locks
    the media rows in ascending id order and never commits.
    """

    def __init__(self, repository: MediaAttachmentRepository, clock: Clock = utc_now) -> None:
        self._repository = repository
        self._clock = clock

    async def execute(
        self, media_ids: Sequence[UUID], owner_module: str, ref_id: UUID | None
    ) -> None:
        wanted = set(media_ids)
        if not wanted:
            return
        now = self._clock()
        locked = await self._repository.lock_media(wanted)
        await self._repository.release([record.id for record in locked], owner_module, ref_id, now)
