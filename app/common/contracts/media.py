"""Media ports. Owner: media. Consumers of `MediaReader`: users, events, places, reports.

Holds `MediaImageValue`, the registry's shared alias used by `PersonRefValue`, and the
`MediaReader` users needs; `MediaAttachmentService` arrives with the media epic. Until then users
binds `MediaReader` to an interim adapter with no images.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class MediaImageValue:
    media_id: UUID
    url: str
    alt_text: str | None
    width: int
    height: int


class MediaReader(Protocol):
    async def get_images(
        self, media_ids: Collection[UUID]
    ) -> Mapping[UUID, MediaImageValue]: ...  # ready + visible only

    async def get_restricted_images(
        self, media_ids: Collection[UUID], ttl_seconds: int = 300
    ) -> Mapping[UUID, MediaImageValue]: ...  # staff and case review: signed URLs
