from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.media.domain.entities import MediaRecord, NewMediaObject, ProcessedImage
from app.modules.media.domain.enums import RejectionReason


class MediaObjectRepository(Protocol):
    async def get_owned(self, media_id: UUID, owner_id: UUID) -> MediaRecord | None:
        """The caller's own object; another user's object and an unknown id are `None`."""
        ...

    async def list_by_ids(self, media_ids: Collection[UUID]) -> Sequence[MediaRecord]:
        """The objects that exist; unknown ids are left out. No visibility filtering."""
        ...

    async def get_owned_for_update(self, media_id: UUID, owner_id: UUID) -> MediaRecord | None:
        """The caller's own object, row-locked until the transaction ends."""
        ...

    async def mark_ready(
        self, media_id: UUID, *, image: ProcessedImage, object_key: str, ready_at: datetime
    ) -> None:
        """`uploading` to `ready` with the processed file's facts; the caller commits."""
        ...

    async def mark_rejected(self, media_id: UUID, reason: RejectionReason) -> None:
        """`uploading` to `rejected`; the caller commits."""
        ...

    async def add(self, media: NewMediaObject) -> None:
        """Insert an `uploading` object and flush; the caller commits."""
        ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...
