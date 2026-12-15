from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.modules.requests.domain.enums import (
    RequestStatus,
    RequestType,
    StatusDetail,
    SubjectKind,
)


@dataclass(frozen=True, slots=True)
class SubjectDto:
    kind: SubjectKind
    label: str
    event_id: UUID | None
    case_number: str | None
    target_type: str | None
    category_code: str | None
    category_label: str | None


@dataclass(frozen=True, slots=True)
class RequestItemDto:
    request_id: UUID
    type: RequestType
    status: RequestStatus
    status_detail: StatusDetail
    subject: SubjectDto
    created_at: datetime
    updated_at: datetime
    deadline_at: datetime | None


@dataclass(frozen=True, slots=True)
class RequestPageDto:
    items: tuple[RequestItemDto, ...]
    page: int
    limit: int
    total_items: int


@dataclass(frozen=True, slots=True)
class TimelineEntryDto:
    status_detail: StatusDetail
    occurred_at: datetime
    note: str | None


@dataclass(frozen=True, slots=True)
class ActionDto:
    kind: str
    available_until: datetime | None


@dataclass(frozen=True, slots=True)
class RefsDto:
    event_id: UUID | None
    participation_id: UUID | None
    export_id: UUID | None
    case_id: UUID | None
    decision_id: UUID | None


@dataclass(frozen=True, slots=True)
class RequestDetailDto:
    item: RequestItemDto
    timeline: tuple[TimelineEntryDto, ...]
    reason: str | None
    reply_outcome: str | None
    actions: tuple[ActionDto, ...]
    refs: RefsDto


@dataclass(frozen=True, slots=True)
class SourceEventDto:
    """The part of an outbox envelope a projection needs."""

    outbox_id: UUID
    aggregate_seq: int
    occurred_at: datetime
