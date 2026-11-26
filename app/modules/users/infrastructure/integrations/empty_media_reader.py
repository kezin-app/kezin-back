"""INTERIM (epic 3): stands in for media `MediaReader` until the media epic.

No image exists yet, so avatar and cover are `null`.
"""

from collections.abc import Collection, Mapping
from uuid import UUID

from app.common.contracts.media import MediaImageValue


class EmptyMediaReader:
    """INTERIM (epic 3): stands in for media `MediaReader` until the media epic."""

    async def get_images(self, media_ids: Collection[UUID]) -> Mapping[UUID, MediaImageValue]:
        return {}

    async def get_restricted_images(
        self, media_ids: Collection[UUID], ttl_seconds: int = 300
    ) -> Mapping[UUID, MediaImageValue]:
        return {}
