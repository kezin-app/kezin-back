from collections.abc import Mapping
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


@dataclass(frozen=True, slots=True)
class CreateUploadCommand:
    purpose: ImagePurpose
    content_type: str
    size_bytes: int


@dataclass(frozen=True, slots=True)
class UploadReservationDto:
    media_id: UUID
    upload_url: str
    upload_method: str
    upload_headers: Mapping[str, str]
    upload_expires_at: datetime


@dataclass(frozen=True, slots=True)
class HideMedia:
    """`reports.moderation_action.applied` on an image (hide types only)."""

    media_id: UUID
    action_id: UUID
    occurred_at: datetime
    appeal_until: datetime | None


@dataclass(frozen=True, slots=True)
class RestoreMedia:
    """`reports.moderation_action.reverted` on an image."""

    media_id: UUID
    reverted_action_id: UUID
    occurred_at: datetime


@dataclass(frozen=True, slots=True)
class RemoveMedia:
    """`reports.moderation_action.finalized` on an image."""

    media_id: UUID
    action_id: UUID


@dataclass(frozen=True, slots=True)
class EraseUserMedia:
    """`users.user.deleted` v2: the held media (`held_all` when a media scope lists no ids)."""

    user_id: UUID
    held_ids: frozenset[UUID]
    held_all: bool


@dataclass(frozen=True, slots=True)
class ReleaseMediaHold:
    """`users.legal_hold.released` for module media (`all_media` when it lists no ids)."""

    user_id: UUID
    media_ids: frozenset[UUID]
    all_media: bool
