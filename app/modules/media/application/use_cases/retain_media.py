import logging
from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from app.modules.media.domain.interfaces.repositories import MediaAttachmentRepository

logger = logging.getLogger(__name__)


class RetainMediaUseCase:
    """`MediaAttachmentService.retain` (`_ports.md`; BRQ-11 R9, R10).

    `retain_until = max(existing, until)`: a retention is never shortened. Unknown ids are
    skipped. The reason is logged without personal data. Locks the media rows in ascending id
    order and never commits.
    """

    def __init__(self, repository: MediaAttachmentRepository) -> None:
        self._repository = repository

    async def execute(self, media_ids: Collection[UUID], until: datetime, reason: str) -> None:
        wanted = set(media_ids)
        if not wanted:
            return
        locked = await self._repository.lock_media(wanted)
        changed = await self._repository.retain([record.id for record in locked], until)
        logger.info(
            "media_retained requested=%s changed=%s reason=%s", len(wanted), changed, reason
        )
