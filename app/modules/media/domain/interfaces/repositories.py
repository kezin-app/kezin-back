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

    async def update_alt_text(self, media_id: UUID, alt_text: str | None) -> None:
        """Set or clear the alt text; the caller commits."""
        ...

    async def mark_file_deleted(self, media_id: UUID, deleted_at: datetime) -> None:
        """Record that the stored files are discarded; the row stays so the id answers 404."""
        ...

    async def lock_owned(self, owner_id: UUID) -> Sequence[MediaRecord]:
        """Every object of one uploader, row-locked in ascending id order."""
        ...

    async def hold(self, media_ids: Collection[UUID]) -> None:
        """Mark the objects as legally held: `retain_until` becomes the hold marker."""
        ...

    async def release_hold(self, media_ids: Collection[UUID]) -> None:
        """Clear `retain_until` of the objects that carry exactly the hold marker."""
        ...

    async def get_for_update(self, media_id: UUID) -> MediaRecord | None:
        """Any object by id, row-locked until the transaction ends (moderation, jobs)."""
        ...

    async def mark_hidden(
        self, media_id: UUID, *, action_id: UUID, hidden_at: datetime, retain_until: datetime | None
    ) -> None:
        """`visible` to `hidden`; `retain_until` becomes the later of the stored value and the
        given one."""
        ...

    async def mark_visible(self, media_id: UUID) -> None:
        """`hidden` to `visible`; clears `hidden_at` and `hidden_by_action_id`."""
        ...

    async def mark_removed(self, media_id: UUID) -> None:
        """`hidden` to `removed`; `retain_until` is kept."""
        ...

    async def set_object_key(self, media_id: UUID, object_key: str) -> None: ...

    async def add(self, media: NewMediaObject) -> None:
        """Insert an `uploading` object and flush; the caller commits."""
        ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...


class MediaAttachmentRepository(Protocol):
    async def has_active_attachment(self, media_id: UUID) -> bool: ...

    async def lock_media(self, media_ids: Collection[UUID]) -> Sequence[MediaRecord]:
        """The existing objects, row-locked in ascending id order (the documented lock order)."""
        ...

    async def has_active_attachment_elsewhere(
        self, media_id: UUID, owner_module: str, ref_id: UUID | None
    ) -> bool:
        """An active attachment of the object other than (`owner_module`, `ref_id`)."""
        ...

    async def add_active(
        self, media_id: UUID, owner_module: str, ref_id: UUID | None, attached_at: datetime
    ) -> None:
        """Insert the active attachment; an identical active one makes this a no-op."""
        ...

    async def release(
        self,
        media_ids: Collection[UUID],
        owner_module: str,
        ref_id: UUID | None,
        released_at: datetime,
    ) -> int:
        """Set `released_at` on the matching active attachments; returns how many."""
        ...

    async def release_module(
        self, media_ids: Collection[UUID], owner_module: str, released_at: datetime
    ) -> int:
        """Release every active attachment of `owner_module` of these objects, any reference."""
        ...

    async def clear_retention(self, media_ids: Collection[UUID]) -> int:
        """Set `retain_until` to null for the existing objects; returns how many changed."""
        ...

    async def retain(self, media_ids: Collection[UUID], until: datetime) -> int:
        """`retain_until = max(existing, until)` for the existing objects; never shortened."""
        ...


class MediaPurgeRepository(Protocol):
    """The candidate queries of the purge jobs (media.md §7). Each takes an optional `media_id`
    so a job re-reads the same predicate for one row in the statement that deletes it (AD-5)."""

    async def find_abandoned(
        self, before: datetime, limit: int, media_id: UUID | None = None
    ) -> Sequence[UUID]:
        """`uploading` rows created before `before`."""
        ...

    async def find_orphans(
        self, now: datetime, orphan_before: datetime, limit: int, media_id: UUID | None = None
    ) -> Sequence[UUID]:
        """Visible `ready` objects with a file, no active attachment, no retention in the future
        (the legal-hold marker included) and an orphan clock older than `orphan_before`. The
        clock is the later of `ready_at` and the last release."""
        ...

    async def find_removed(
        self, now: datetime, limit: int, media_id: UUID | None = None
    ) -> Sequence[UUID]:
        """Objects with a file and no active attachment that are `removed`, or `hidden` with
        `retain_until` before `now`."""
        ...

    async def delete_row(self, media_id: UUID) -> None:
        """Delete an `uploading` row (an abandoned reservation)."""
        ...
