from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.common.pagination.schemas import PaginationMeta
from app.modules.reports.application.dto import (
    CreateReportCommand,
    ReportCategoryDto,
    ReportCategoryPageDto,
)
from app.modules.reports.domain.enums import Category, TargetType

# Contract schemas of reports.yaml; class names match the component names.


class ReportTargetType(StrEnum):
    EVENT = TargetType.EVENT.value
    USER = TargetType.USER.value
    AVATAR = TargetType.AVATAR.value
    COVER_PHOTO = TargetType.COVER_PHOTO.value
    MESSAGE = TargetType.MESSAGE.value
    INVITATION = TargetType.INVITATION.value
    PLATFORM = TargetType.PLATFORM.value
    PHOTO = TargetType.PHOTO.value


class ReportCategoryCode(StrEnum):
    """r10 is system-generated and never accepted from clients."""

    R1 = Category.R1.value
    R2 = Category.R2.value
    R3 = Category.R3.value
    R4 = Category.R4.value
    R5 = Category.R5.value
    R6 = Category.R6.value
    R7 = Category.R7.value
    R8 = Category.R8.value
    R9 = Category.R9.value
    R10 = Category.R10.value
    R11 = Category.R11.value
    R12 = Category.R12.value
    R13 = Category.R13.value
    R14 = Category.R14.value
    R15 = Category.R15.value
    R16 = Category.R16.value
    R17 = Category.R17.value


class ReportCaseKind(StrEnum):
    REPORT = "report"
    APPEAL = "appeal"
    GUEST_COMPLAINT = "guest_complaint"


class ReportCaseStatus(StrEnum):
    """Status shown to the reporter (BRQ-11 4.6, S2, AC5)."""

    RECEIVED = "received"
    IN_REVIEW = "in_review"
    ANSWERED = "answered"
    APPEALED = "appealed"
    CLOSED = "closed"


class ReportCategory(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: ReportCategoryCode
    label: str = Field(..., description="Localized category name.")
    shows_emergency_hint: bool = Field(
        ..., description="True for R1; the client shows the 112 hint before submission."
    )
    allows_image_rights_claim: bool = Field(
        ..., description="True for R13; the client asks whether the reporter is in the photo."
    )

    @classmethod
    def from_dto(cls, dto: ReportCategoryDto) -> ReportCategory:
        return cls(
            code=ReportCategoryCode(dto.code.value),
            label=dto.label,
            shows_emergency_hint=dto.shows_emergency_hint,
            allows_image_rights_claim=dto.allows_image_rights_claim,
        )


class ReportCategoryPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ReportCategory]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: ReportCategoryPageDto) -> ReportCategoryPageResponse:
        return cls(
            items=[ReportCategory.from_dto(item) for item in dto.items],
            pagination=dto.pagination,
        )


class ReportCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_type: ReportTargetType
    target_id: UUID | None = Field(..., description="Id of the target; null only for `platform`.")
    category: ReportCategoryCode
    description: str = Field(
        ...,
        min_length=20,
        max_length=1000,
        description="What happened, 20-1 000 characters (A2). User content, stored as written.",
    )
    evidence_media_ids: list[UUID] = Field(
        ...,
        max_length=3,
        json_schema_extra={"uniqueItems": True},
        description="Screenshots uploaded beforehand (purpose report_evidence, up to 5 MB each).",
    )
    happened_offline: bool
    offline_date: date | None = Field(
        ..., description="Required when happened_offline is true; not in the future."
    )
    contact_allowed: bool
    is_depicted_person: bool = Field(
        ...,
        description=(
            "Only with category r13 on avatar, cover_photo or photo: the reporter states they "
            "are the identifiable person and objects."
        ),
    )

    @field_validator("evidence_media_ids")
    @classmethod
    def _unique_evidence(cls, value: list[UUID]) -> list[UUID]:
        if len(set(value)) != len(value):
            raise ValueError("items must be unique")
        return value

    def to_command(self) -> CreateReportCommand:
        return CreateReportCommand(
            target_type=TargetType(self.target_type.value),
            target_id=self.target_id,
            category=Category(self.category.value),
            description=self.description,
            evidence_media_ids=tuple(self.evidence_media_ids),
            happened_offline=self.happened_offline,
            offline_date=self.offline_date,
            contact_allowed=self.contact_allowed,
            is_depicted_person=self.is_depicted_person,
        )


class ReportCaseCreatedResponse(BaseModel):
    """Automatic acknowledgment (R2); also the documented shape of the stored idempotent body."""

    model_config = ConfigDict(extra="forbid")

    case_id: UUID
    case_number: str = Field(..., pattern=r"^KZ-\d{4}-\d{6}$")
    kind: ReportCaseKind
    status: ReportCaseStatus
    created_at: datetime
    due_at: datetime = Field(..., description="created_at + 20 calendar days; never moves (R3).")
    review_due_at: datetime | None = Field(
        ..., description="For an objection to an automated decision only."
    )
    is_existing: bool = Field(
        ..., description="True when an existing open case was returned instead of a new one (A3)."
    )
