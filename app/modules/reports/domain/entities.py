from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from app.modules.reports.domain.enums import (
    AppealOutcome,
    AppealSubjectType,
    CaseKind,
    CaseOutcome,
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


@dataclass(frozen=True)
class CaseStatusChange:
    """One move of a case between statuses, as `reports.case.status_changed` reports it."""

    case_id: UUID
    case_number: str
    kind: CaseKind
    reporter_user_id: UUID | None
    reporter_email: str | None
    previous_status: CaseStatus
    status: CaseStatus
    outcome: CaseOutcome | None
    appeal_outcome: AppealOutcome | None
    appeal_until: datetime | None
    notify_subject_user_id: UUID | None
    occurred_at: datetime


@dataclass(frozen=True)
class CaseToClose:
    """A locked case with what the close operation needs (reports.md §2.1)."""

    id: UUID
    case_number: str
    kind: CaseKind
    status: CaseStatus
    severity: Severity | None
    reporter_user_id: UUID | None
    reporter_email: str | None
    outcome: CaseOutcome | None
    appeal_outcome: AppealOutcome | None
    appeal_until: datetime | None
    has_permanent_ban: bool
    retained_media_ids: tuple[UUID, ...]


@dataclass(frozen=True)
class HistoryEntry:
    status: CaseStatus
    occurred_at: datetime


@dataclass(frozen=True)
class AppealSubjectRecord:
    """What an appeal case appeals (reports.md §2.1 `appeal_of_*`), with the data of its title."""

    subject_type: AppealSubjectType
    subject_id: UUID
    case_number: str | None
    decision_type: str | None


@dataclass(frozen=True)
class CaseViewRecord:
    """The caller's own case as stored: the case row, its snapshot, history, evidence and links."""

    id: UUID
    case_number: str
    kind: CaseKind
    target_type: TargetType
    target_id: UUID | None
    target_owner_user_id: UUID | None
    target_title: str | None
    category: Category
    description: str | None
    evidence_media_ids: tuple[UUID, ...]
    happened_offline: bool
    offline_date: date | None
    contact_allowed: bool
    status: CaseStatus
    created_at: datetime
    due_at: datetime
    review_due_at: datetime | None
    history: tuple[HistoryEntry, ...]
    reply_text: str | None
    replied_at: datetime | None
    outcome: CaseOutcome | None
    appeal_outcome: AppealOutcome | None
    appeal_until: datetime | None
    appeal_case_id: UUID | None
    appeal_of: AppealSubjectRecord | None
