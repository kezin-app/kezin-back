from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.modules.media.domain.enums import (
    ImagePurpose,
    MediaStatus,
    MediaVisibility,
    RejectionReason,
)


@dataclass(frozen=True, slots=True)
class MediaRecord:
    """One media object as the read side sees it (media.md §2.1)."""

    id: UUID
    owner_user_id: UUID
    purpose: ImagePurpose
    status: MediaStatus
    rejection_reason: RejectionReason | None
    visibility: MediaVisibility
    alt_text: str | None
    object_key: str | None
    width: int | None
    height: int | None
    created_at: datetime
    file_deleted_at: datetime | None
    staging_key: str = ""
    declared_size_bytes: int = 0
    retain_until: datetime | None = None
    hidden_by_action_id: UUID | None = None
    stored_content_type: str | None = None


@dataclass(frozen=True, slots=True)
class NewMediaObject:
    """A reserved upload: the row is written `uploading` with its staging key."""

    id: UUID
    owner_user_id: UUID
    purpose: ImagePurpose
    declared_content_type: str
    declared_size_bytes: int
    staging_key: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class UploadTarget:
    """What a client needs to upload one object: `method url` with exactly `headers`."""

    url: str
    method: str
    headers: Mapping[str, str]
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class ProcessedImage:
    """The re-encoded file of an accepted upload: no metadata, real type and size."""

    body: bytes
    content_type: str
    width: int
    height: int
    sha256: str
