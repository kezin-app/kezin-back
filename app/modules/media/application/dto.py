from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.common.contracts.media import MediaImageValue
from app.modules.media.domain.enums import (
    ImagePurpose,
    MediaStatus,
    MediaVisibility,
    RejectionReason,
)


@dataclass(frozen=True, slots=True)
class MediaObjectDto:
    media_id: UUID
    purpose: ImagePurpose
    status: MediaStatus
    rejection_reason: RejectionReason | None
    visibility: MediaVisibility
    image: MediaImageValue | None
    created_at: datetime
