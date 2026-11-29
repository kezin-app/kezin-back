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
