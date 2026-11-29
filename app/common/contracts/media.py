"""Media ports. Owner: media. Consumers: users, events, places, reports.

Holds `MediaImageValue`, the registry's shared alias used by `PersonRefValue`, `MediaReader` and
`MediaAttachmentService` with its four exceptions, exactly as `_ports.md` declares them.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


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


MediaPurpose = Literal["avatar", "cover", "event_photo", "report_evidence", "place_photo"]


class MediaNotFound(Exception): ...  # MEDIA_NOT_FOUND (404)


class MediaNotReady(Exception): ...  # MEDIA_NOT_READY (409)


class MediaPurposeMismatch(Exception): ...  # MEDIA_PURPOSE_MISMATCH (422)


class MediaAlreadyClaimed(Exception): ...  # MEDIA_ALREADY_CLAIMED (409)


class MediaAttachmentService(Protocol):
    async def attach(
        self,
        session: AsyncSession,
        owner_id: UUID,
        media_ids: Sequence[UUID],
        purpose: MediaPurpose,
        owner_module: str,
        ref_id: UUID | None = None,
    ) -> Mapping[UUID, MediaImageValue]: ...  # checks owner, purpose, ready, visible

    async def release(
        self,
        session: AsyncSession,
        media_ids: Sequence[UUID],
        owner_module: str,
        ref_id: UUID | None = None,
    ) -> None: ...

    async def retain(
        self,
        session: AsyncSession,
        media_ids: Collection[UUID],
        until: datetime,
        reason: str,
    ) -> None: ...  # BRQ-11 R9, R10
