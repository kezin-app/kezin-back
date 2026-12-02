from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.common.pagination.schemas import PaginationMeta
from app.common.pagination.utils import build_pagination_meta
from app.modules.requests.application.dto import RequestItemDto, RequestPageDto, SubjectDto
from app.modules.requests.domain.enums import (
    RequestStatus as RequestStatusValue,
)
from app.modules.requests.domain.enums import (
    RequestType as RequestTypeValue,
)
from app.modules.requests.domain.enums import StatusDetail, SubjectKind

# Contract schemas of requests.yaml; class names match the component names.


class RequestGroup(StrEnum):
    """Active = under_review; Completed = all other states. Trace BRQ-02 4.6."""

    ACTIVE = "active"
    COMPLETED = "completed"


class RequestType(StrEnum):
    APPEAL = RequestTypeValue.APPEAL.value
    JOIN_REQUEST = RequestTypeValue.JOIN_REQUEST.value
    EXPORT = RequestTypeValue.EXPORT.value
    REPORT = RequestTypeValue.REPORT.value
    MODERATION_DECISION = RequestTypeValue.MODERATION_DECISION.value


class RequestStatus(StrEnum):
    UNDER_REVIEW = RequestStatusValue.UNDER_REVIEW.value
    APPROVED = RequestStatusValue.APPROVED.value
    REJECTED = RequestStatusValue.REJECTED.value
    CANCELLED = RequestStatusValue.CANCELLED.value
    DONE = RequestStatusValue.DONE.value


class RequestStatusDetail(StrEnum):
    PENDING = StatusDetail.PENDING.value
    APPROVED = StatusDetail.APPROVED.value
    APPROVED_WAITLISTED = StatusDetail.APPROVED_WAITLISTED.value
    DECLINED = StatusDetail.DECLINED.value
    EXPIRED = StatusDetail.EXPIRED.value
    CANCELLED = StatusDetail.CANCELLED.value
    UNDER_REVIEW = StatusDetail.UNDER_REVIEW.value
    UPHELD = StatusDetail.UPHELD.value
    REJECTED = StatusDetail.REJECTED.value
    RESOLVED = StatusDetail.RESOLVED.value
    RECEIVED = StatusDetail.RECEIVED.value
    IN_REVIEW = StatusDetail.IN_REVIEW.value
    ANSWERED = StatusDetail.ANSWERED.value
    CLOSED = StatusDetail.CLOSED.value
    PREPARING = StatusDetail.PREPARING.value
    READY = StatusDetail.READY.value
    APPLIED = StatusDetail.APPLIED.value
    APPEALED = StatusDetail.APPEALED.value
    LIFTED = StatusDetail.LIFTED.value


class RequestSubjectKind(StrEnum):
    EVENT = SubjectKind.EVENT.value
    ACCOUNT = SubjectKind.ACCOUNT.value
    CASE = SubjectKind.CASE.value


class RequestSubject(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: RequestSubjectKind
    label: str = Field(
        ...,
        description='Event title exactly as written, the localized "Account", or the case number.',
    )
    event_id: UUID | None
    case_number: str | None = Field(
        ..., description="Human-readable, e.g. KZ-2026-000123. Trace BRQ-11 4.7."
    )

    @classmethod
    def from_dto(cls, dto: SubjectDto) -> Self:
        return cls(
            kind=RequestSubjectKind(dto.kind.value),
            label=dto.label,
            event_id=dto.event_id,
            case_number=dto.case_number,
        )


class RequestItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: UUID
    type: RequestType
    status: RequestStatus
    status_detail: RequestStatusDetail
    subject: RequestSubject
    created_at: datetime
    updated_at: datetime
    deadline_at: datetime | None = Field(
        ...,
        description=(
            "Reply deadline of a case (created + 20 calendar days) or of an appeal / export. "
            "Trace BRQ-11 S2.1."
        ),
    )

    @classmethod
    def from_dto(cls, dto: RequestItemDto) -> Self:
        return cls(
            request_id=dto.request_id,
            type=RequestType(dto.type.value),
            status=RequestStatus(dto.status.value),
            status_detail=RequestStatusDetail(dto.status_detail.value),
            subject=RequestSubject.from_dto(dto.subject),
            created_at=dto.created_at,
            updated_at=dto.updated_at,
            deadline_at=dto.deadline_at,
        )


class RequestPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[RequestItem]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: RequestPageDto) -> Self:
        return cls(
            items=[RequestItem.from_dto(item) for item in dto.items],
            pagination=build_pagination_meta(
                page=dto.page, limit=dto.limit, total_items=dto.total_items
            ),
        )


class RequestSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active_count: int = Field(..., ge=0)
