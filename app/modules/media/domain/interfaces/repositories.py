from collections.abc import Collection, Sequence
from typing import Protocol
from uuid import UUID

from app.modules.media.domain.entities import MediaRecord, NewMediaObject


class MediaObjectRepository(Protocol):
    async def get_owned(self, media_id: UUID, owner_id: UUID) -> MediaRecord | None:
        """The caller's own object; another user's object and an unknown id are `None`."""
        ...

    async def list_by_ids(self, media_ids: Collection[UUID]) -> Sequence[MediaRecord]:
        """The objects that exist; unknown ids are left out. No visibility filtering."""
        ...

    async def add(self, media: NewMediaObject) -> None:
        """Insert an `uploading` object and flush; the caller commits."""
        ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...
