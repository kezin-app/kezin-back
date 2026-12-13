from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from app.common.contracts.event_facts import EventRefValue
from app.common.contracts.media import MediaImageValue
from app.common.contracts.people import PersonRefValue
from app.common.pagination.schemas import PaginationMeta
from app.modules.reports.domain.entities import (
    AdminActionRecord,
    AdminAutomatedDecisionRecord,
    AdminCaseDetailRecord,
    AdminPartyHistoryRecord,
    AdminPoliceReportRecord,
    InvitationFileReportRecord,
    InvitationFileState,
    StopWordRecord,
)
from app.modules.reports.domain.enums import (
    ActionType,
    AgeCheckOutcome,
    AppealOutcome,
    AppealSubjectType,
    CaseKind,
    CaseOutcome,
    Category,
    EventReviewReason,
    GroupDecision,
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
class CreateReportCommand:
    target_type: TargetType
    target_id: UUID | None
    category: Category
    description: str
    evidence_media_ids: tuple[UUID, ...]
    happened_offline: bool
    offline_date: date | None
    contact_allowed: bool
    is_depicted_person: bool


@dataclass(frozen=True)
class ReportCategoryDto:
    code: Category
    label: str
    shows_emergency_hint: bool
    allows_image_rights_claim: bool


@dataclass(frozen=True)
class ReportCategoryPageDto:
    items: tuple[ReportCategoryDto, ...]
    pagination: PaginationMeta


@dataclass(frozen=True)
class CaseTargetDto:
    target_type: TargetType
    target_id: UUID | None
    title: str


@dataclass(frozen=True)
class CaseTimelineEntryDto:
    status: str
    occurred_at: datetime


@dataclass(frozen=True)
class CaseReplyDto:
    text: str
    replied_at: datetime
    outcome: CaseOutcome | None
    appeal_outcome: AppealOutcome | None


@dataclass(frozen=True)
class AppealSubjectDto:
    subject_type: AppealSubjectType
    subject_id: UUID
    title: str


@dataclass(frozen=True)
class ReportCaseDto:
    """The reporter's or appellant's view of an own case (reports.yaml `ReportCaseResponse`)."""

    case_id: UUID
    case_number: str
    kind: CaseKind
    target: CaseTargetDto
    category_code: Category
    category_label: str
    description: str | None
    evidence: tuple[MediaImageValue, ...]
    happened_offline: bool
    offline_date: date | None
    contact_allowed: bool
    status: str
    created_at: datetime
    due_at: datetime
    review_due_at: datetime | None
    timeline: tuple[CaseTimelineEntryDto, ...]
    reply: CaseReplyDto | None
    appeal_until: datetime | None
    can_appeal: bool
    appeal_case_id: UUID | None
    appeal_of: AppealSubjectDto | None


@dataclass(frozen=True)
class DecisionRuleDto:
    code: str
    title: str


@dataclass(frozen=True)
class ReportDecisionDto:
    """The affected user's notice of a moderation action (reports.yaml `ReportDecisionResponse`).
    Never carries the reporter or the reporter's text (R4)."""

    moderation_action_id: UUID
    decision_type: ActionType
    title: str
    restriction_kind: RestrictionKind | None
    target: CaseTargetDto
    rule: DecisionRuleDto
    facts: str
    decided_at: datetime
    starts_at: datetime
    ends_at: datetime | None
    status: str
    appeal_until: datetime | None
    can_appeal: bool
    appeal_case_id: UUID | None


@dataclass(frozen=True)
class AutomatedDecisionMetricDto:
    label: str
    value: int
    threshold: int
    unit: str
    comparison_text: str


@dataclass(frozen=True)
class AutomatedDecisionDto:
    """The affected user's notice of an automated measure (reports.yaml
    `ReportAutomatedDecisionResponse`)."""

    automated_decision_id: UUID
    decision_type: str
    title: str
    explanation: str
    metric: AutomatedDecisionMetricDto
    how_to_lift: str
    subject: CaseTargetDto | None
    applied_at: datetime
    ends_at: datetime | None
    status: str
    lifted_at: datetime | None
    lift_reason: str | None
    can_appeal: bool
    appeal_case_id: UUID | None
    appeal_status: str | None
    appeal_outcome: AppealOutcome | None


@dataclass(frozen=True)
class CreateGuestComplaintCommand:
    email: str
    target_type: TargetType
    event_id: UUID | None
    category: Category
    description: str
    happened_offline: bool
    offline_date: date | None


@dataclass(frozen=True)
class GuestComplaintAckDto:
    case_number: str
    created_at: datetime
    due_at: datetime


@dataclass(frozen=True)
class CreateAppealCommand:
    subject_type: AppealSubjectType
    subject_id: UUID
    description: str | None
    evidence_media_ids: tuple[UUID, ...]


@dataclass(frozen=True)
class StaffRefDto:
    user_id: UUID
    display_name: str
    role: str


@dataclass(frozen=True)
class AdminDeadlinesDto:
    created_at: datetime
    legal_due_at: datetime
    target_due_at: datetime | None
    triage_due_at: datetime | None
    deadline_alerted_at: datetime | None
    overdue_at: datetime | None
    is_overdue: bool


@dataclass(frozen=True)
class AdminQueueItemDto:
    item_kind: QueueItemKind
    case_id: UUID | None
    case_group_id: UUID | None
    case_number: str | None
    case_kind: CaseKind
    title: str
    target_type: TargetType
    category: Category | None  # None for an event review
    severity: Severity | None
    status: str
    reports_count: int
    deadlines: AdminDeadlinesDto
    assignee: StaffRefDto | None
    review_reasons: tuple[EventReviewReason, ...]


@dataclass(frozen=True)
class AdminQueuePageDto:
    items: tuple[AdminQueueItemDto, ...]
    total_items: int


@dataclass(frozen=True)
class AdminCaseListItemDto:
    case_id: UUID
    case_number: str
    case_group_id: UUID | None
    kind: CaseKind
    status: str
    outcome: CaseOutcome | None
    category: Category | None  # None for an event review
    severity: Severity | None
    target_type: TargetType
    target_id: UUID | None
    target_title: str
    reporter: PersonRefValue | None
    target_owner: PersonRefValue | None
    is_bad_faith: bool
    created_at: datetime
    due_at: datetime


@dataclass(frozen=True)
class AdminCasePageDto:
    items: tuple[AdminCaseListItemDto, ...]
    total_items: int


@dataclass(frozen=True)
class AdminReplyTemplateDto:
    template_id: UUID
    purpose: ReplyTemplatePurpose
    outcome: str | None
    title: str
    body: str


@dataclass(frozen=True)
class AdminReplyTemplatePageDto:
    items: tuple[AdminReplyTemplateDto, ...]
    total_items: int


@dataclass(frozen=True)
class AdminAssignableStaffDto:
    staff_id: UUID
    display_name: str
    role: str


@dataclass(frozen=True)
class AdminActionDto:
    action: AdminActionRecord
    actor: StaffRefDto | None
    subject: PersonRefValue | None
    status: str


@dataclass(frozen=True)
class AdminActionPageDto:
    items: tuple[AdminActionDto, ...]
    total_items: int


@dataclass(frozen=True)
class AdminSeverityGuidanceDto:
    default_severity: Severity | None
    same_level_actions_last_12_months: int
    suggested_severity: Severity | None


@dataclass(frozen=True)
class AdminPartyHistoryDto:
    history: AdminPartyHistoryRecord
    recent_cases: tuple[AdminCaseListItemDto, ...]


@dataclass(frozen=True)
class AdminTimelineEntryDto:
    status: str
    occurred_at: datetime
    actor: StaffRefDto | None


@dataclass(frozen=True)
class AdminPoliceReportDto:
    report: AdminPoliceReportRecord
    recorded_by: StaffRefDto


@dataclass(frozen=True)
class AdminCaseDetailDto:
    case: AdminCaseDetailRecord
    category_name: str | None
    severity_guidance: AdminSeverityGuidanceDto
    reporter: PersonRefValue | None
    target_owner: PersonRefValue | None
    snapshot_images: tuple[MediaImageValue, ...]
    evidence: tuple[MediaImageValue, ...]
    is_target_removed: bool
    deadlines: AdminDeadlinesDto
    assignee: StaffRefDto | None
    replied_by: StaffRefDto | None
    appeal_decided_by: StaffRefDto | None
    timeline: tuple[AdminTimelineEntryDto, ...]
    actions: tuple[AdminActionDto, ...]
    police_reports: tuple[AdminPoliceReportDto, ...]
    reporter_history: AdminPartyHistoryDto | None
    target_owner_history: AdminPartyHistoryDto | None


@dataclass(frozen=True)
class RegisterAdminCaseCommand:
    """`admin_reports_register_case`: a guest e-mail complaint or a staff-initiated case."""

    kind: CaseKind
    reporter_email: str | None
    received_at: datetime
    target_type: TargetType
    target_id: UUID | None
    category: Category
    description: str


@dataclass(frozen=True)
class AdminCaseRegisteredDto:
    case_id: UUID
    case_number: str
    due_at: datetime


@dataclass(frozen=True)
class RecordPoliceReportCommand:
    police_report_ref: str
    reported_at: datetime
    note: str | None


@dataclass(frozen=True)
class CreateAdminActionCommand:
    """`AdminReportActionCreateRequest` with the domain enums."""

    case_id: UUID | None
    action_type: ActionType
    target_type: TargetType
    target_id: UUID
    rule_code: str | None
    reason: str | None
    severity: Severity | None
    restriction_kind: RestrictionKind | None
    duration_days: int | None
    is_interim: bool
    is_suspected_minor: bool
    reverts_action_id: UUID | None
    automated_decision_id: UUID | None
    evidence_ref: str | None
    authority_order_ref: str | None
    expected_target_state: str | None
    review_round: int | None
    restore_reason: LiftReason | None


@dataclass(frozen=True)
class ReplyToCaseCommand:
    """`AdminReportReplyRequest` with the domain enums."""

    outcome: CaseOutcome
    template_id: UUID
    reply_text: str
    apply_to_group: bool
    is_bad_faith: bool


@dataclass(frozen=True)
class DecideAppealCommand:
    """`AdminReportAppealDecisionRequest` with the domain enums."""

    appeal_outcome: AppealOutcome
    rule_code: str
    reason: str
    template_id: UUID
    reply_text: str


@dataclass(frozen=True)
class ResolveAgeCheckCommand:
    outcome: AgeCheckOutcome
    rule_code: str
    reason: str
    evidence_ref: str | None


@dataclass(frozen=True)
class AdminAutomatedDecisionPageDto:
    items: tuple[AdminAutomatedDecisionRecord, ...]
    total_items: int


@dataclass(frozen=True)
class InvitationFileReportDto:
    report: InvitationFileReportRecord
    reporter: PersonRefValue | None
    event: EventRefValue | None


@dataclass(frozen=True)
class InvitationCooldownDto:
    cooldown_id: UUID
    source: str
    is_active: bool
    applied_at: datetime
    until: datetime


@dataclass(frozen=True)
class SenderHistoryDto:
    sent_total: int
    sent_last_30_days: int
    reported_last_30_days: int
    cooldowns: tuple[InvitationCooldownDto, ...]


@dataclass(frozen=True)
class InvitationFileDto:
    """The staff view of one invitation-report file (admin `AdminReportInvitationFileResponse`)."""

    file: InvitationFileState
    sender: PersonRefValue
    is_overdue: bool
    reports: tuple[InvitationFileReportDto, ...]
    sender_history: SenderHistoryDto
    earlier_restrictions: tuple[AdminActionDto, ...]


@dataclass(frozen=True)
class ResolveInvitationFileCommand:
    decision: GroupDecision
    rule_code: str | None
    reason: str | None
    cooldown_days: int | None
    template_id: UUID


@dataclass(frozen=True)
class AdminStopWordDto:
    word: StopWordRecord
    added_by: StaffRefDto
    updated_by: StaffRefDto | None


@dataclass(frozen=True)
class AdminStopWordPageDto:
    items: tuple[AdminStopWordDto, ...]
    total_items: int


@dataclass(frozen=True)
class CreateStopWordCommand:
    """`AdminReportStopWordCreateRequest` with the domain enums."""

    term: str
    language: StopWordLanguage
    severity: StopWordSeverity


@dataclass(frozen=True)
class UpdateStopWordCommand:
    """`AdminReportStopWordUpdateRequest`: a missing field keeps the stored value."""

    term: str | None
    severity: StopWordSeverity | None
    reason: str | None
