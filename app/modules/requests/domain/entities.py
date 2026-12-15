from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.modules.requests.domain.enums import (
    ReplyOutcome,
    RequestStatus,
    RequestType,
    StatusDetail,
    SubjectKind,
)


@dataclass(frozen=True, slots=True)
class Request:
    """One row of My requests (requests.md §2.1)."""

    id: UUID
    user_id: UUID
    type: RequestType
    status: RequestStatus
    status_detail: StatusDetail
    subject_kind: SubjectKind
    subject_event_id: UUID | None
    subject_event_title: str | None
    case_number: str | None
    report_target_type: str | None
    report_category: str | None
    deadline_at: datetime | None
    reason_code: str | None
    reply_outcome: ReplyOutcome | None
    appeal_until: datetime | None
    link_expires_at: datetime | None
    join_request_id: UUID | None
    case_id: UUID | None
    decision_id: UUID | None
    export_id: UUID | None
    source_aggregate_seq: int
    source_updated_at: datetime
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


@dataclass(frozen=True, slots=True)
class TimelineEntry:
    status_detail: StatusDetail
    note_code: str | None
    occurred_at: datetime
