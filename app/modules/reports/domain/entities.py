from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from app.modules.reports.domain.enums import (
    CaseKind,
    CaseSource,
    CaseStatus,
    Category,
    Severity,
    TargetType,
)


@dataclass(frozen=True)
class NewCaseSnapshot:
    """The target as it was at submission (reports.md §2.4)."""

    id: UUID
    target_type: TargetType
    target_id: UUID
    owner_user_id: UUID | None
    title: str
    payload: dict[str, Any]
    media_ids: tuple[UUID, ...]
    captured_at: datetime


@dataclass(frozen=True)
class NewCase:
    """A case to insert with its first history row (reports.md §2.1, §2.2)."""

    id: UUID
    case_number: str
    kind: CaseKind
    source: CaseSource
    reporter_user_id: UUID | None
    reporter_email: str | None
    target_type: TargetType
    target_id: UUID | None
    target_owner_user_id: UUID | None
    snapshot_id: UUID | None
    category: Category
    severity: Severity | None
    description: str | None
    happened_offline: bool
    offline_date: date | None
    contact_allowed: bool
    is_depicted_person: bool
    status: CaseStatus
    due_at: datetime
    triage_due_at: datetime
    target_due_at: datetime
    review_due_at: datetime | None
    created_at: datetime


@dataclass(frozen=True)
class CaseRecord:
    """What a caller needs of a stored case: the acknowledgment (BRQ-11 R2)."""

    id: UUID
    case_number: str
    kind: CaseKind
    status: CaseStatus
    created_at: datetime
    due_at: datetime
    review_due_at: datetime | None


@dataclass(frozen=True)
class OpenedCase:
    case: CaseRecord
    is_existing: bool
