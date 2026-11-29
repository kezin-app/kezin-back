from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.common.responses.person_ref import MediaImage
from app.modules.media.application.dto import MediaObjectDto
from app.modules.media.domain.enums import (
    ImagePurpose,
    MediaStatus,
    MediaVisibility,
)

# Contract schemas of media.yaml; class names match the component names.


RejectionReasonValue = Literal["too_large", "unsupported_format", "unreadable"]


class MediaPurpose(StrEnum):
    AVATAR = ImagePurpose.AVATAR.value
    COVER = ImagePurpose.COVER.value
    EVENT_PHOTO = ImagePurpose.EVENT_PHOTO.value
    REPORT_EVIDENCE = ImagePurpose.REPORT_EVIDENCE.value
    PLACE_PHOTO = ImagePurpose.PLACE_PHOTO.value


class MediaObjectResponse(BaseModel):
    """An own media object with its processing state and moderation visibility."""

    model_config = ConfigDict(extra="forbid")

    media_id: UUID
    purpose: MediaPurpose
    status: MediaStatus
    rejection_reason: RejectionReasonValue | None
    visibility: MediaVisibility
    image: MediaImage | None
    created_at: datetime

    @classmethod
    def from_dto(cls, dto: MediaObjectDto) -> MediaObjectResponse:
        return cls(
            media_id=dto.media_id,
            purpose=MediaPurpose(dto.purpose.value),
            status=dto.status,
            rejection_reason=None if dto.rejection_reason is None else dto.rejection_reason.value,
            visibility=dto.visibility,
            image=None if dto.image is None else MediaImage.from_value(dto.image),
            created_at=dto.created_at,
        )
