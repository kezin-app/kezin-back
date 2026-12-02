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
