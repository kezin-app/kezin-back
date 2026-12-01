"""INTERIM (epic 14): stands in for media `MediaAttachmentService` until the media epic.

No media object can be claimed, so `attach` refuses every id as unknown; `release` and `retain`
have nothing to act on.
"""

from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.media import MediaImageValue, MediaNotFound, MediaPurpose


class NoMediaAttachments:
    """INTERIM (epic 14): stands in for media `MediaAttachmentService` until the media epic."""

    async def attach(
        self,
        session: AsyncSession,
        owner_id: UUID,
        media_ids: Sequence[UUID],
        purpose: MediaPurpose,
        owner_module: str,
        ref_id: UUID | None = None,
    ) -> Mapping[UUID, MediaImageValue]:
        if media_ids:
            raise MediaNotFound
        return {}

    async def release(
        self,
        session: AsyncSession,
        media_ids: Sequence[UUID],
        owner_module: str,
        ref_id: UUID | None = None,
    ) -> None:
        return None

    async def retain(
        self,
        session: AsyncSession,
        media_ids: Collection[UUID],
        until: datetime,
        reason: str,
    ) -> None:
        return None
