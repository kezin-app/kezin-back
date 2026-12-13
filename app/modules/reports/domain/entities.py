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
    EventReviewReason,
    GroupDecision,
    GroupKind,
    GroupStatus,
    LiftReason,
    QueueItemKind,
    ReplyTemplatePurpose,
    RestrictionKind,
    Severity,
    StopWordLanguage,
    StopWordSeverity,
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
    category: Category | None  # None for an event review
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
    # When the complaint arrived; a staff-registered e-mail complaint predates `created_at`.
    received_at: datetime | None = None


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
    decided_at: datetime | None = None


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
class StopWordRecord:
    """A row of the stop-word list as the admin list shows it (reports.md §2.9)."""

    id: UUID
    term: str
    normalized_term: str
    language: StopWordLanguage
    severity: StopWordSeverity
    added_by_staff_id: UUID
    added_at: datetime
    updated_by_staff_id: UUID | None
    updated_at: datetime | None
    archived_at: datetime | None

    @property
    def is_archived(self) -> bool:
        return self.archived_at is not None


@dataclass(frozen=True)
class StopWordFilter:
    """Filters of `admin_reports_list_stop_words`; `query` is matched inside the normalized
    term, after the same normalization."""

    archived: bool
    query: str | None
    language: StopWordLanguage | None
    severity: StopWordSeverity | None


@dataclass(frozen=True)
class FinalizationState:
    """What the photo-finalization rule reads of an action and its case at fire time."""

    action: ModerationActionRecord
    finalized: bool
    is_system_hide: bool
    has_pending_appeal: bool
    case_decided: bool
    case_due_at: datetime | None
    claim_unfounded: bool  # the case of the hide answered no_violation_found and stood
    target_hide_finalized: bool  # another standing hide of the same image is already final


@dataclass(frozen=True)
class TargetHide:
    """One hide of an image with the facts of its case (BRQ-11 R8; BRQ-13 D-39)."""

    action: ModerationActionRecord
    finalized: bool
    case_kind: CaseKind | None  # None for a hide without a case
    case_status: CaseStatus | None
    case_outcome: CaseOutcome | None
    case_appeal_outcome: AppealOutcome | None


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
    expected_target_state: str | None


@dataclass(frozen=True)
class DeadlineCase:
    """A case with the clocks the deadline job reads (reports.md §2.1)."""

    id: UUID
    case_number: str
    kind: CaseKind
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


@dataclass(frozen=True)
class AdminQueueEntry:
    """One row of the moderation queue: a case, or a case group or invitation file standing for
    its open member cases (admin `AdminReportQueueItem`)."""

    item_kind: QueueItemKind
    case_id: UUID | None
    case_group_id: UUID | None
    case_number: str | None
    case_kind: CaseKind
    title: str | None
    subject_user_id: UUID | None
    target_type: TargetType
    category: Category | None  # None for an event review
    severity: Severity | None
    status: CaseStatus
    reports_count: int
    created_at: datetime
    legal_due_at: datetime
    target_due_at: datetime | None
    triage_due_at: datetime | None
    deadline_alerted_at: datetime | None
    overdue_at: datetime | None
    assignee_staff_id: UUID | None
    review_reasons: tuple[EventReviewReason, ...]  # empty unless an event review


@dataclass(frozen=True)
class AdminCaseListEntry:
    """One row of the staff case search (admin `AdminReportCaseListItem`)."""

    case_id: UUID
    case_number: str
    case_group_id: UUID | None
    kind: CaseKind
    status: CaseStatus
    outcome: CaseOutcome | None
    category: Category | None  # None for an event review
    severity: Severity | None
    target_type: TargetType
    target_id: UUID | None
    target_title: str | None
    reporter_user_id: UUID | None
    target_owner_user_id: UUID | None
    is_bad_faith: bool
    created_at: datetime
    due_at: datetime


@dataclass(frozen=True)
class AdminQueueFilter:
    item_kind: QueueItemKind | None
    case_kinds: tuple[CaseKind, ...]
    severities: tuple[Severity, ...]
    statuses: tuple[CaseStatus, ...]
    assignee_staff_id: UUID | None
    unassigned: bool
    overdue_only: bool


@dataclass(frozen=True)
class AdminCaseFilter:
    case_number: str | None
    reporter_user_id: UUID | None
    target_owner_user_id: UUID | None
    target_type: TargetType | None
    target_id: UUID | None
    kind: CaseKind | None
    status: CaseStatus | None
    is_bad_faith: bool | None
    case_group_id: UUID | None


@dataclass(frozen=True)
class ReplyTemplateRecord:
    id: UUID
    code: str
    purpose: ReplyTemplatePurpose
    outcome: str | None
    texts: dict[str, dict[str, str]]


@dataclass(frozen=True)
class AdminActionRecord:
    """A stored action as staff see it (admin `AdminReportActionResponse`); `reverted_by_action_id`
    is the `restore` row that reverts it."""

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
    age_check_due_at: datetime | None
    age_check_outcome: str | None
    starts_at: datetime
    ends_at: datetime | None
    appeal_until: datetime | None
    reverts_action_id: UUID | None
    reverted_by_action_id: UUID | None
    automated_decision_id: UUID | None
    evidence_ref: str | None
    authority_order_ref: str | None
    expected_target_state: str | None
    review_round: int | None
    restore_reason: LiftReason | None
    rejected_at: datetime | None
    rejection_reason: str | None
    created_at: datetime


@dataclass(frozen=True)
class AdminActionFilter:
    """Filters of `admin_reports_list_actions`; `status` is the derived action status."""

    subject_user_id: UUID | None = None
    case_id: UUID | None = None
    target_type: TargetType | None = None
    target_id: UUID | None = None
    action_type: ActionType | None = None
    status: str | None = None


@dataclass(frozen=True)
class AdminTimelineRecord:
    status: CaseStatus
    occurred_at: datetime
    actor_staff_id: UUID | None


@dataclass(frozen=True)
class AdminPoliceReportRecord:
    id: UUID
    case_id: UUID
    police_report_ref: str
    reported_at: datetime
    note: str | None
    recorded_by: UUID
    recorded_at: datetime


@dataclass(frozen=True)
class AdminGroupRecord:
    id: UUID
    kind: GroupKind
    status: GroupStatus
    member_count: int


@dataclass(frozen=True)
class AdminSnapshotRecord:
    title: str
    payload: dict[str, Any]
    media_ids: tuple[UUID, ...]
    captured_at: datetime


@dataclass(frozen=True)
class AdminAppealSubjectRecord:
    subject_type: AppealSubjectType
    case_id: UUID | None
    moderation_action_id: UUID | None
    automated_decision_id: UUID | None
    decided_by: UUID | None


@dataclass(frozen=True)
class AdminCaseDetailRecord:
    id: UUID
    case_number: str
    kind: CaseKind
    source: CaseSource
    status: CaseStatus
    outcome: CaseOutcome | None
    appeal_outcome: AppealOutcome | None
    category: Category | None  # None for an event review
    severity: Severity | None
    triaged_at: datetime | None
    description: str | None
    happened_offline: bool
    offline_date: date | None
    contact_allowed: bool
    is_depicted_person: bool
    is_bad_faith: bool
    reporter_user_id: UUID | None
    reporter_email: str | None
    target_type: TargetType
    target_id: UUID | None
    target_owner_user_id: UUID | None
    snapshot: AdminSnapshotRecord | None
    evidence_media_ids: tuple[UUID, ...]
    created_at: datetime
    due_at: datetime
    target_due_at: datetime | None
    triage_due_at: datetime | None
    review_due_at: datetime | None
    deadline_alerted_at: datetime | None
    overdue_at: datetime | None
    assignee_staff_id: UUID | None
    group: AdminGroupRecord | None
    appeal_subject: AdminAppealSubjectRecord | None
    reply_text: str | None
    replied_at: datetime | None
    replied_by_staff_id: UUID | None
    appeal_until: datetime | None
    timeline: tuple[AdminTimelineRecord, ...]
    police_reports: tuple[AdminPoliceReportRecord, ...]


@dataclass(frozen=True)
class AdminPartyHistoryRecord:
    user_id: UUID
    reports_filed: int
    reports_filed_bad_faith: int
    cases_against: int
    actions_last_12_months: int
    recent_cases: tuple[AdminCaseListEntry, ...]


@dataclass(frozen=True)
class AdminCaseState:
    """A locked case with what triage, assignment, the reply and the appeal decision read."""

    id: UUID
    case_number: str
    kind: CaseKind
    status: CaseStatus
    severity: Severity | None
    group_id: UUID | None
    created_at: datetime
    due_at: datetime
    appeal_until: datetime | None
    reply_text: str | None
    target_type: TargetType
    target_id: UUID | None
    target_owner_user_id: UUID | None
    review_round: int | None
    reporter_user_id: UUID | None = None
    reporter_email: str | None = None
    outcome: CaseOutcome | None = None
    replied_by_staff_id: UUID | None = None
    triaged_at: datetime | None = None  # set only when staff chose the severity
    appeal_subject_type: AppealSubjectType | None = None
    appeal_of_case_id: UUID | None = None
    appeal_of_action_id: UUID | None = None
    appeal_of_automated_decision_id: UUID | None = None


@dataclass(frozen=True)
class AdminAutomatedDecisionFilter:
    """Filters of `admin_reports_list_automated_decisions`."""

    user_id: UUID | None = None
    status: AutomatedDecisionStatus | None = None


@dataclass(frozen=True)
class AdminAutomatedDecisionRecord:
    """An automated decision as staff list it (admin `AdminReportAutomatedDecision`)."""

    id: UUID
    user_id: UUID
    decision_type: AutomatedDecisionType
    subject_id: UUID | None
    metric_name: str
    metric_value: int
    threshold: int
    unit: str
    status: AutomatedDecisionStatus
    applied_at: datetime
    ends_at: datetime | None
    lifted_at: datetime | None
    lift_reason: LiftReason | None


@dataclass(frozen=True)
class InvitationFileState:
    """One invitation-report file: the `invitation_sender` group of one sender (BRQ-13 S9, 4.6,
    4.7 invitationReportFile)."""

    id: UUID
    sender_user_id: UUID
    status: GroupStatus
    decision: GroupDecision | None
    opened_at: datetime
    decided_at: datetime | None
    closed_at: datetime | None
    nearest_due_at: datetime


@dataclass(frozen=True)
class InvitationFileReportRecord:
    """One reporter's case in a file, with its own legal deadline (R15, A24)."""

    case_id: UUID
    case_number: str
    reporter_user_id: UUID | None
    invitation_id: UUID
    created_at: datetime
    due_at: datetime
    status: CaseStatus


@dataclass(frozen=True)
class InvitationCooldownRecord:
    """An invitation cooldown of the sender: an automated decision or a moderator restriction.
    `ended_at` is when it was lifted or reverted early."""

    id: UUID
    source: str
    applied_at: datetime
    ends_at: datetime | None
    ended_at: datetime | None
