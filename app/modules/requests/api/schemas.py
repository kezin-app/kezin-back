from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.common.pagination.schemas import PaginationMeta
from app.common.pagination.utils import build_pagination_meta
from app.modules.requests.application.dto import (
    RequestDetailDto,
    RequestItemDto,
    RequestPageDto,
    SubjectDto,
)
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


class RequestReportTargetType(StrEnum):
    EVENT = "event"
    USER = "user"
    AVATAR = "avatar"
    COVER_PHOTO = "cover_photo"
    MESSAGE = "message"
    INVITATION = "invitation"
    PLATFORM = "platform"
    PHOTO = "photo"


class RequestReportCategory(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(..., pattern=r"^r([1-9]|1[0-7])$", description="Report category R1-R17.")
    label: str = Field(..., description="Localized category name.")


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

    target_type: RequestReportTargetType | None = Field(
        ...,
        description=(
            "What a report is about, for a report row; null for every other row. "
            "Trace BRQ-11 S2 step 1, 4.7."
        ),
    )
    category: RequestReportCategory | None = Field(
        ...,
        description="Category the reporter chose, localized, for a report row; null otherwise.",
    )

    @classmethod
    def from_dto(cls, dto: SubjectDto) -> Self:
        return cls(
            kind=RequestSubjectKind(dto.kind.value),
            label=dto.label,
            event_id=dto.event_id,
            case_number=dto.case_number,
            target_type=(
                None if dto.target_type is None else RequestReportTargetType(dto.target_type)
            ),
            category=(
                None
                if dto.category_code is None or dto.category_label is None
                else RequestReportCategory(code=dto.category_code, label=dto.category_label)
            ),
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


class RequestTimelineEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status_detail: RequestStatusDetail
    occurred_at: datetime
    note: str | None = Field(
        ..., description='Localized reason, e.g. "Event started" or "Event cancelled" (BRQ-05 A7).'
    )


class RequestActionKind(StrEnum):
    CANCEL_JOIN_REQUEST = "cancel_join_request"
    DOWNLOAD_EXPORT = "download_export"
    OPEN_REPLY = "open_reply"
    APPEAL = "appeal"


class RequestAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: RequestActionKind = Field(
        ...,
        description=(
            "cancel_join_request → participations cancel operation with refs.event_id (decision "
            "R1: refs.participation_id stays null); download_export → GET "
            "/v1/users/me/data-exports/{refs.export_id}/download; open_reply → the reports case "
            "detail with refs.case_id; appeal → reports appeal operation with refs.case_id or "
            "refs.decision_id. Trace BRQ-02 S8.4."
        ),
    )
    available_until: datetime | None = Field(
        ..., description="End of the appeal window (14 days) or of the export link (7 days)."
    )


class RequestRefs(BaseModel):
    """Ids in the owning modules for the actions; null when not applicable."""

    model_config = ConfigDict(extra="forbid")

    event_id: UUID | None
    participation_id: UUID | None
    export_id: UUID | None
    case_id: UUID | None
    decision_id: UUID | None


class RequestDetailResponse(RequestItem):
    model_config = ConfigDict(extra="forbid")

    timeline: list[RequestTimelineEntry]
    reason: str | None = Field(
        ..., description="Localized reason of a decision (rule, facts) or of a rejection."
    )
    reply_outcome: Literal["action_taken", "no_violation_found"] | None = Field(
        ...,
        description="The only outcome a reporter sees about another user's sanction. Trace BRQ-11 A8.",
    )
    actions: list[RequestAction]
    refs: RequestRefs

    @classmethod
    def from_detail(cls, dto: RequestDetailDto) -> Self:
        item = RequestItem.from_dto(dto.item)
        return cls(
            **item.model_dump(),
            timeline=[
                RequestTimelineEntry(
                    status_detail=RequestStatusDetail(entry.status_detail.value),
                    occurred_at=entry.occurred_at,
                    note=entry.note,
                )
                for entry in dto.timeline
            ],
            reason=dto.reason,
            reply_outcome=dto.reply_outcome,  # type: ignore[arg-type]
            actions=[
                RequestAction(kind=RequestActionKind(a.kind), available_until=a.available_until)
                for a in dto.actions
            ],
            refs=RequestRefs(
                event_id=dto.refs.event_id,
                participation_id=dto.refs.participation_id,
                export_id=dto.refs.export_id,
                case_id=dto.refs.case_id,
                decision_id=dto.refs.decision_id,
            ),
        )
