from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from app.modules.reports.domain.enums import (
    ActionType,
    ActorKind,
    AppealOutcome,
    AppealSubjectType,
    AutomatedDecisionStatus,
    AutomatedDecisionType,
    CaseKind,
    CaseOutcome,
    CaseSource,
    CaseStatus,
    Category,
    LiftReason,
    RestrictionKind,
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
    appeal_subject_type: AppealSubjectType | None = None
    appeal_of_case_id: UUID | None = None
    appeal_of_action_id: UUID | None = None
    appeal_of_automated_decision_id: UUID | None = None
    review_round: int | None = None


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


@dataclass(frozen=True)
class NewModerationAction:
    """One action to insert (reports.md §2.7). Business columns are never updated afterwards."""

    id: UUID
    case_id: UUID | None
    group_id: UUID | None
    actor_kind: ActorKind
    actor_staff_id: UUID | None
    action_type: ActionType
    restriction_kind: RestrictionKind | None
    target_type: TargetType
    target_id: UUID
    subject_user_id: UUID | None
    rule_code: str | None
    reason: str | None
    severity: Severity | None
    is_interim: bool
    is_suspected_minor: bool
    expected_target_state: str | None
    review_round: int | None
    restore_reason: LiftReason | None
    age_check_due_at: datetime | None
    starts_at: datetime
    ends_at: datetime | None
    appeal_until: datetime | None
    reverts_action_id: UUID | None
    automated_decision_id: UUID | None
    evidence_ref: str | None
    authority_order_ref: str | None
    police_report_ref: str | None
    created_at: datetime
    applied_emitted_at: datetime | None


@dataclass(frozen=True)
class ModerationActionRecord:
    """A stored action with what the dispatch job and the revert rules read."""

    id: UUID
    case_id: UUID | None
    group_id: UUID | None
    actor_kind: ActorKind
    action_type: ActionType
    restriction_kind: RestrictionKind | None
    target_type: TargetType
    target_id: UUID
    subject_user_id: UUID | None
    rule_code: str | None
    severity: Severity | None
    is_interim: bool
    is_suspected_minor: bool
    expected_target_state: str | None
    review_round: int | None
    starts_at: datetime
    ends_at: datetime | None
    appeal_until: datetime | None
    age_check_due_at: datetime | None
    age_check_outcome: str | None
    applied_emitted_at: datetime | None
    ended_emitted_at: datetime | None
    is_reverted: bool
    created_at: datetime


@dataclass(frozen=True)
class DecisionRecord:
    """An action addressed to its subject, with the case data of the notice (reports.md §2.7)."""

    id: UUID
    action_type: ActionType
    restriction_kind: RestrictionKind | None
    target_type: TargetType
    target_id: UUID
    subject_user_id: UUID
    target_title: str | None
    rule_code: str
    reason: str
    created_at: datetime
    starts_at: datetime
    ends_at: datetime | None
    appeal_until: datetime | None
    finalized: bool
    ended: bool
    is_reverted: bool
    appeal_case_id: UUID | None


@dataclass(frozen=True)
class NewAutomatedDecision:
    """An automated measure to record (reports.md §2.8). `ends_at` is set by reports."""

    id: UUID
    user_id: UUID
    decision_type: AutomatedDecisionType
    source_module: str
    source_outbox_id: UUID | None
    subject_type: str | None
    subject_id: UUID | None
    subject_snapshot_id: UUID | None
    metric_name: str
    metric_value: int
    metric_numerator: int | None
    metric_denominator: int | None
    threshold: int
    unit: str
    applied_at: datetime
    ends_at: datetime | None
    created_at: datetime


@dataclass(frozen=True)
class AutomatedDecisionRecord:
    """A stored automated decision with the state of its appeal."""

    id: UUID
    user_id: UUID
    decision_type: AutomatedDecisionType
    subject_type: str | None
    subject_id: UUID | None
    subject_title: str | None
    metric_name: str
    metric_value: int
    threshold: int
    unit: str
    status: AutomatedDecisionStatus
    applied_at: datetime
    ends_at: datetime | None
    lifted_at: datetime | None
    lift_reason: str | None
    appeal_case_id: UUID | None
    appeal_case_status: CaseStatus | None
    appeal_outcome: AppealOutcome | None


@dataclass(frozen=True)
class StopWordTerm:
    """An active stop-word term as screening reads it (reports.md §2.9)."""

    id: UUID
    term: str
    normalized_term: str
    language: str
    severity: str


@dataclass(frozen=True)
class StopWordFingerprint:
    """What changed in the list: row counts and the latest change time. Compared to decide
    whether a process cache is stale."""

    rows: int
    active: int
    changed_at: datetime | None


@dataclass(frozen=True)
class FinalizationState:
    """What the photo-finalization rule reads of an action and its case at fire time."""

    action: ModerationActionRecord
    finalized: bool
    is_system_hide: bool
    has_pending_appeal: bool
    case_decided: bool
    case_due_at: datetime | None


@dataclass(frozen=True)
class AppealableCase:
    """A case the caller may appeal the reply of (reports.md §2.1)."""

    id: UUID
    case_number: str
    kind: CaseKind
    status: CaseStatus
    outcome: CaseOutcome | None
    appeal_until: datetime | None
    reporter_user_id: UUID | None
    reporter_email: str | None
    severity: Severity | None
    has_appeal: bool


@dataclass(frozen=True)
class AppealableAction:
    """A moderation decision addressed to the caller (reports.md §2.7)."""

    id: UUID
    appeal_until: datetime | None
    is_reverted: bool
    has_appeal: bool


@dataclass(frozen=True)
class AppealableDecision:
    """An automated decision of the caller (reports.md §2.8)."""

    id: UUID
    status: AutomatedDecisionStatus
    has_appeal: bool


@dataclass(frozen=True)
class ReviewCaseRef:
    """An `event_review` case of an event round."""

    id: UUID
    review_round: int
    status: CaseStatus


@dataclass(frozen=True)
class RejectedActionRef:
    """The action an owner module rejected (reports.md §2.7 `rejected_at`)."""

    id: UUID
    case_id: UUID | None
    action_type: ActionType


@dataclass(frozen=True)
class DeadlineCase:
    """A case with the clocks the deadline job reads (reports.md §2.1)."""

    id: UUID
    case_number: str
    status: CaseStatus
    received_at: datetime
    due_at: datetime
    review_due_at: datetime | None
    alerted: bool
    overdue: bool


@dataclass(frozen=True)
class PurgedCases:
    """What a retention purge removed: the case ids and the images media can delete now."""

    case_ids: tuple[UUID, ...]
    media_ids: tuple[UUID, ...]
