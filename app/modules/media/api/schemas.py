from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.common.responses.person_ref import MediaImage
from app.modules.media.application.dto import (
    CreateUploadCommand,
    MediaObjectDto,
    UploadReservationDto,
)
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


class MediaUploadRequest(BaseModel):
    """What to reserve. The type and the upper size limit are checked by the use case so the
    answer is `MEDIA_UNSUPPORTED_FORMAT` or `MEDIA_TOO_LARGE`, not a generic validation error."""

    model_config = ConfigDict(extra="forbid")

    purpose: MediaPurpose
    content_type: str
    size_bytes: int = Field(
        ...,
        ge=1,
        description="At most 10 MB; 5 MB (5242880) for report_evidence. Trace BRQ-02 R12, BRQ-11 4.7.",
    )

    def to_command(self) -> CreateUploadCommand:
        return CreateUploadCommand(
            purpose=ImagePurpose(self.purpose.value),
            content_type=self.content_type,
            size_bytes=self.size_bytes,
        )


class MediaUploadResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_id: UUID
    upload_url: str = Field(..., json_schema_extra={"format": "uri"})
    upload_method: Literal["PUT"]
    upload_headers: dict[str, str] = Field(
        ..., description="Headers the client must send with the PUT (Content-Type, Content-Length)."
    )
    upload_expires_at: datetime

    @classmethod
    def from_dto(cls, dto: UploadReservationDto) -> Self:
        return cls(
            media_id=dto.media_id,
            upload_url=dto.upload_url,
            upload_method="PUT",
            upload_headers=dict(dto.upload_headers),
            upload_expires_at=dto.upload_expires_at,
        )


class MediaAltTextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    alt_text: str | None = Field(
        ...,
        max_length=120,
        description="Trimmed; empty or null clears it. Trace BRQ-02 R12.",
    )


# Contract schemas of media.admin.yaml.


class AdminMediaUploadRequest(BaseModel):
    """A place photo to reserve. The type and the upper size limit are checked by the use case so
    the answer is `MEDIA_UNSUPPORTED_FORMAT` or `MEDIA_TOO_LARGE`."""

    model_config = ConfigDict(extra="forbid")

    purpose: Literal["place_photo"]
    content_type: str
    size_bytes: int = Field(..., ge=1, description="At most 10 MB. Trace BRQ-13 S6, D-24.")

    def to_command(self) -> CreateUploadCommand:
        return CreateUploadCommand(
            purpose=ImagePurpose.PLACE_PHOTO,
            content_type=self.content_type,
            size_bytes=self.size_bytes,
        )


class AdminMediaUploadResponse(MediaUploadResponse):
    pass


class AdminMediaObjectResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_id: UUID
    status: MediaStatus
    rejection_reason: RejectionReasonValue | None
    image: MediaImage | None

    @classmethod
    def from_dto(cls, dto: MediaObjectDto) -> AdminMediaObjectResponse:
        return cls(
            media_id=dto.media_id,
            status=dto.status,
            rejection_reason=None if dto.rejection_reason is None else dto.rejection_reason.value,
            image=None if dto.image is None else MediaImage.from_value(dto.image),
        )
