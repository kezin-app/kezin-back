from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    WithJsonSchema,
    field_validator,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

from app.common.admin.paging import build_admin_page
from app.common.pagination.schemas import PaginationMeta, PaginationParams
from app.common.responses.event_ref import EventRef, EventState
from app.common.responses.person_ref import MediaImage, PersonRef
from app.modules.reports.application.dto import (
    AdminActionDto,
    AdminActionPageDto,
    AdminAssignableStaffDto,
    AdminAutomatedDecisionPageDto,
    AdminCaseDetailDto,
    AdminCaseListItemDto,
    AdminCasePageDto,
    AdminCaseRegisteredDto,
    AdminDeadlinesDto,
    AdminPartyHistoryDto,
    AdminPoliceReportDto,
    AdminQueueItemDto,
    AdminQueuePageDto,
    AdminReplyTemplateDto,
    AdminReplyTemplatePageDto,
    AdminStopWordDto,
    AdminStopWordPageDto,
    AppealSubjectDto,
    AutomatedDecisionDto,
    AutomatedDecisionMetricDto,
    CaseReplyDto,
    CaseTargetDto,
    CaseTimelineEntryDto,
    CreateAdminActionCommand,
    CreateAppealCommand,
    CreateGuestComplaintCommand,
    CreateReportCommand,
    CreateStopWordCommand,
    DecideAppealCommand,
    DecisionRuleDto,
    GuestComplaintAckDto,
    InvitationFileDto,
    RecordPoliceReportCommand,
    RegisterAdminCaseCommand,
    ReplyToCaseCommand,
    ReportCaseDto,
    ReportCategoryDto,
    ReportCategoryPageDto,
    ReportDecisionDto,
    ResolveAgeCheckCommand,
    ResolveInvitationFileCommand,
    StaffRefDto,
    UpdateStopWordCommand,
)
from app.modules.reports.application.mappers.target_title_mapper import localized_target_title
from app.modules.reports.domain.entities import AdminAutomatedDecisionRecord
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
    QueueItemKind,
    ReplyTemplatePurpose,
    RestrictionKind,
    Severity,
    StopWordLanguage,
    StopWordSeverity,
    TargetType,
)
from app.modules.reports.domain.enums import LiftReason as DomainLiftReason

# Contract schemas of reports.yaml; class names match the component names.


class ReportTargetType(StrEnum):
    EVENT = TargetType.EVENT.value
    USER = TargetType.USER.value
    AVATAR = TargetType.AVATAR.value
    COVER_PHOTO = TargetType.COVER_PHOTO.value
    MESSAGE = TargetType.MESSAGE.value
    INVITATION = TargetType.INVITATION.value
    PLATFORM = TargetType.PLATFORM.value
    PHOTO = TargetType.PHOTO.value


class ReportCategoryCode(StrEnum):
    """r10 is system-generated and never accepted from clients."""

    R1 = Category.R1.value
    R2 = Category.R2.value
    R3 = Category.R3.value
    R4 = Category.R4.value
    R5 = Category.R5.value
    R6 = Category.R6.value
    R7 = Category.R7.value
    R8 = Category.R8.value
    R9 = Category.R9.value
    R10 = Category.R10.value
    R11 = Category.R11.value
    R12 = Category.R12.value
    R13 = Category.R13.value
    R14 = Category.R14.value
    R15 = Category.R15.value
    R16 = Category.R16.value
    R17 = Category.R17.value


class ReportCaseKind(StrEnum):
    REPORT = "report"
    APPEAL = "appeal"
    GUEST_COMPLAINT = "guest_complaint"


class ReportCaseStatus(StrEnum):
    """Status shown to the reporter (BRQ-11 4.6, S2, AC5)."""

    RECEIVED = "received"
    IN_REVIEW = "in_review"
    ANSWERED = "answered"
    APPEALED = "appealed"
    CLOSED = "closed"


class ReportCategory(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: ReportCategoryCode
    label: str = Field(..., description="Localized category name.")
    shows_emergency_hint: bool = Field(
        ..., description="True for R1; the client shows the 112 hint before submission."
    )
    allows_image_rights_claim: bool = Field(
        ..., description="True for R13; the client asks whether the reporter is in the photo."
    )

    @classmethod
    def from_dto(cls, dto: ReportCategoryDto) -> ReportCategory:
        return cls(
            code=ReportCategoryCode(dto.code.value),
            label=dto.label,
            shows_emergency_hint=dto.shows_emergency_hint,
            allows_image_rights_claim=dto.allows_image_rights_claim,
        )


class ReportCategoryPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ReportCategory]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: ReportCategoryPageDto) -> ReportCategoryPageResponse:
        return cls(
            items=[ReportCategory.from_dto(item) for item in dto.items],
            pagination=dto.pagination,
        )


class ReportCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_type: ReportTargetType
    target_id: UUID | None = Field(..., description="Id of the target; null only for `platform`.")
    category: ReportCategoryCode
    description: str = Field(
        ...,
        min_length=20,
        max_length=1000,
        description="What happened, 20-1 000 characters (A2). User content, stored as written.",
    )
    evidence_media_ids: list[UUID] = Field(
        ...,
        max_length=3,
        json_schema_extra={"uniqueItems": True},
        description="Screenshots uploaded beforehand (purpose report_evidence, up to 5 MB each).",
    )
    happened_offline: bool
    offline_date: date | None = Field(
        ..., description="Required when happened_offline is true; not in the future."
    )
    contact_allowed: bool
    is_depicted_person: bool = Field(
        ...,
        description=(
            "Only with category r13 on avatar, cover_photo or photo: the reporter states they "
            "are the identifiable person and objects."
        ),
    )

    @field_validator("evidence_media_ids")
    @classmethod
    def _unique_evidence(cls, value: list[UUID]) -> list[UUID]:
        if len(set(value)) != len(value):
            raise ValueError("items must be unique")
        return value

    def to_command(self) -> CreateReportCommand:
        return CreateReportCommand(
            target_type=TargetType(self.target_type.value),
            target_id=self.target_id,
            category=Category(self.category.value),
            description=self.description,
            evidence_media_ids=tuple(self.evidence_media_ids),
            happened_offline=self.happened_offline,
            offline_date=self.offline_date,
            contact_allowed=self.contact_allowed,
            is_depicted_person=self.is_depicted_person,
        )


class ReportCaseCreatedResponse(BaseModel):
    """Automatic acknowledgment (R2); also the documented shape of the stored idempotent body."""

    model_config = ConfigDict(extra="forbid")

    case_id: UUID
    case_number: str = Field(..., pattern=r"^KZ-\d{4}-\d{6}$")
    kind: ReportCaseKind
    status: ReportCaseStatus
    created_at: datetime
    due_at: datetime = Field(..., description="created_at + 20 calendar days; never moves (R3).")
    review_due_at: datetime | None = Field(
        ..., description="For an objection to an automated decision only."
    )
    is_existing: bool = Field(
        ..., description="True when an existing open case was returned instead of a new one (A3)."
    )


class ReportCaseOutcome(StrEnum):
    """What the reporter learns about the result of a report (A8)."""

    ACTION_TAKEN = CaseOutcome.ACTION_TAKEN.value
    NO_VIOLATION_FOUND = CaseOutcome.NO_VIOLATION_FOUND.value


class ReportAppealOutcome(StrEnum):
    UPHELD = AppealOutcome.UPHELD.value
    REJECTED = AppealOutcome.REJECTED.value
    RESOLVED = AppealOutcome.RESOLVED.value


class ReportAppealSubjectType(StrEnum):
    CASE_REPLY = AppealSubjectType.CASE_REPLY.value
    MODERATION_DECISION = AppealSubjectType.MODERATION_DECISION.value
    AUTOMATED_DECISION = AppealSubjectType.AUTOMATED_DECISION.value


class ReportTargetSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_type: ReportTargetType
    target_id: UUID | None
    title: str

    @classmethod
    def from_dto(cls, dto: CaseTargetDto) -> ReportTargetSummary:
        return cls(
            target_type=ReportTargetType(dto.target_type.value),
            target_id=dto.target_id,
            title=dto.title,
        )


class ReportCategoryLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: ReportCategoryCode
    label: str = Field(..., description="Localized category name.")


class ReportCaseTimelineEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ReportCaseStatus
    occurred_at: datetime

    @classmethod
    def from_dto(cls, dto: CaseTimelineEntryDto) -> ReportCaseTimelineEntry:
        return cls(status=ReportCaseStatus(dto.status), occurred_at=dto.occurred_at)


class ReportCaseReply(BaseModel):
    """The reasoned reply (R3). `outcome` is set for reports, `appeal_outcome` for appeals."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(..., min_length=1, max_length=4000)
    replied_at: datetime
    outcome: ReportCaseOutcome | None
    appeal_outcome: ReportAppealOutcome | None

    @classmethod
    def from_dto(cls, dto: CaseReplyDto) -> ReportCaseReply:
        return cls(
            text=dto.text,
            replied_at=dto.replied_at,
            outcome=None if dto.outcome is None else ReportCaseOutcome(dto.outcome.value),
            appeal_outcome=(
                None
                if dto.appeal_outcome is None
                else ReportAppealOutcome(dto.appeal_outcome.value)
            ),
        )


class ReportAppealSubject(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_type: ReportAppealSubjectType
    subject_id: UUID = Field(
        ..., description="Case id, moderation action id or automated decision id."
    )
    title: str

    @classmethod
    def from_dto(cls, dto: AppealSubjectDto) -> ReportAppealSubject:
        return cls(
            subject_type=ReportAppealSubjectType(dto.subject_type.value),
            subject_id=dto.subject_id,
            title=dto.title,
        )


class ReportCaseResponse(BaseModel):
    """The reporter's or appellant's view of an own case. Never carries another user's sanction
    details (A8)."""

    model_config = ConfigDict(extra="forbid")

    case_id: UUID
    case_number: str = Field(..., pattern=r"^KZ-\d{4}-\d{6}$")
    kind: ReportCaseKind
    target: ReportTargetSummary
    category: ReportCategoryLabel
    description: str | None = Field(..., max_length=1000)
    evidence: list[MediaImage] = Field(..., max_length=3)
    happened_offline: bool
    offline_date: date | None
    contact_allowed: bool
    status: ReportCaseStatus
    created_at: datetime
    due_at: datetime
    review_due_at: datetime | None
    timeline: list[ReportCaseTimelineEntry]
    reply: ReportCaseReply | None
    appeal_until: datetime | None = Field(
        ...,
        description="End of the 14-day appeal window after the reply; null before the reply and for appeals.",
    )
    can_appeal: bool
    appeal_case_id: UUID | None = Field(
        ..., description="The appeal filed against this case's reply, if any."
    )
    appeal_of: ReportAppealSubject | None

    @classmethod
    def from_dto(cls, dto: ReportCaseDto) -> ReportCaseResponse:
        return cls(
            case_id=dto.case_id,
            case_number=dto.case_number,
            kind=ReportCaseKind(dto.kind.value),
            target=ReportTargetSummary.from_dto(dto.target),
            category=ReportCategoryLabel(
                code=ReportCategoryCode(dto.category_code.value), label=dto.category_label
            ),
            description=dto.description,
            evidence=[MediaImage.from_value(image) for image in dto.evidence],
            happened_offline=dto.happened_offline,
            offline_date=dto.offline_date,
            contact_allowed=dto.contact_allowed,
            status=ReportCaseStatus(dto.status),
            created_at=dto.created_at,
            due_at=dto.due_at,
            review_due_at=dto.review_due_at,
            timeline=[ReportCaseTimelineEntry.from_dto(entry) for entry in dto.timeline],
            reply=None if dto.reply is None else ReportCaseReply.from_dto(dto.reply),
            appeal_until=dto.appeal_until,
            can_appeal=dto.can_appeal,
            appeal_case_id=dto.appeal_case_id,
            appeal_of=None
            if dto.appeal_of is None
            else ReportAppealSubject.from_dto(dto.appeal_of),
        )


class ReportDecisionType(StrEnum):
    """Moderation actions addressed to the affected user; approve and restore are not shown."""

    HIDE_CONTENT = "hide_content"
    REMOVE_CONTENT = "remove_content"
    HIDE_PROFILE_PHOTO = "hide_profile_photo"
    UNPUBLISH_EVENT = "unpublish_event"
    CANCEL_EVENT = "cancel_event"
    DECLINE_EVENT = "decline_event"
    WARN = "warn"
    RESTRICT = "restrict"
    SUSPEND = "suspend"
    BAN = "ban"


class ReportRestrictionKind(StrEnum):
    NO_PUBLIC_EVENT_CREATION = "no_public_event_creation"
    APPROVAL_ONLY_JOINING = "approval_only_joining"
    INVITATION_COOLDOWN = "invitation_cooldown"


class ReportDecisionStatus(StrEnum):
    SCHEDULED = "scheduled"
    ACTIVE = "active"
    ENDED = "ended"
    REVERTED = "reverted"


class ReportRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(
        ...,
        pattern=r"^(P|R)\d{1,2}$",
        description="Community rule (P1-P19) or report category (R1-R17) the decision relies on.",
    )
    title: str = Field(..., description="Localized rule title.")

    @classmethod
    def from_dto(cls, dto: DecisionRuleDto) -> ReportRule:
        return cls(code=dto.code, title=dto.title)


class ReportDecisionResponse(BaseModel):
    """Decision notice for the affected user. Never names the reporter (R4)."""

    model_config = ConfigDict(extra="forbid")

    moderation_action_id: UUID
    decision_type: ReportDecisionType
    title: str = Field(..., description='Localized short description, e.g. "Cover photo hidden".')
    restriction_kind: ReportRestrictionKind | None
    target: ReportTargetSummary
    rule: ReportRule
    facts: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        description="Facts relied on, written by the moderator; never the reporter.",
    )
    decided_at: datetime
    starts_at: datetime
    ends_at: datetime | None = Field(
        ..., description="End of a temporary measure; null for permanent or one-off effects."
    )
    status: ReportDecisionStatus
    appeal_until: datetime | None = Field(
        ..., description="14 days after the notice; null when no longer appealable."
    )
    can_appeal: bool
    appeal_case_id: UUID | None

    @classmethod
    def from_dto(cls, dto: ReportDecisionDto) -> ReportDecisionResponse:
        return cls(
            moderation_action_id=dto.moderation_action_id,
            decision_type=ReportDecisionType(dto.decision_type.value),
            title=dto.title,
            restriction_kind=(
                None
                if dto.restriction_kind is None
                else ReportRestrictionKind(dto.restriction_kind.value)
            ),
            target=ReportTargetSummary.from_dto(dto.target),
            rule=ReportRule.from_dto(dto.rule),
            facts=dto.facts,
            decided_at=dto.decided_at,
            starts_at=dto.starts_at,
            ends_at=dto.ends_at,
            status=ReportDecisionStatus(dto.status),
            appeal_until=dto.appeal_until,
            can_appeal=dto.can_appeal,
            appeal_case_id=dto.appeal_case_id,
        )


class ReportAutomatedDecisionType(StrEnum):
    APPROVAL_ONLY_JOINING = "approval_only_joining"
    INVITATION_COOLDOWN = "invitation_cooldown"
    EVENT_AUTO_HIDE = "event_auto_hide"


class ReportAutomatedDecisionStatus(StrEnum):
    APPLIED = "applied"
    LIFTED = "lifted"


class ReportMetricUnit(StrEnum):
    PERCENT = "percent"
    COUNT = "count"


class LiftReason(StrEnum):
    APPEAL_UPHELD = "appeal_upheld"
    MODERATOR_LIFTED = "moderator_lifted"
    METRIC_RECOVERED = "metric_recovered"
    EXPIRED = "expired"


class ReportAutomatedDecisionMetric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(..., description="Localized metric name.")
    value: int = Field(..., ge=0, description="Metric value at decision time.")
    threshold: int = Field(..., ge=0)
    unit: ReportMetricUnit
    comparison_text: str = Field(..., description='Localized comparison, e.g. "40 % < 50 %" (AC8).')

    @classmethod
    def from_dto(cls, dto: AutomatedDecisionMetricDto) -> ReportAutomatedDecisionMetric:
        return cls(
            label=dto.label,
            value=dto.value,
            threshold=dto.threshold,
            unit=ReportMetricUnit(dto.unit),
            comparison_text=dto.comparison_text,
        )


class ReportAutomatedDecisionResponse(BaseModel):
    """Automated-decision notice (R7; Law 94-V art. 19-1). Trace BRQ-11 S4 step 1, AC8."""

    model_config = ConfigDict(extra="forbid")

    automated_decision_id: UUID
    decision_type: ReportAutomatedDecisionType
    title: str = Field(..., description='Localized, e.g. "Approval-only joining".')
    explanation: str = Field(..., description='Localized "what changed".')
    metric: ReportAutomatedDecisionMetric | None
    how_to_lift: str = Field(..., description="Localized: the metric to reach or the end date.")
    subject: ReportTargetSummary | None = Field(
        ..., description="The event for event_auto_hide; null for account-level measures."
    )
    applied_at: datetime
    ends_at: datetime | None = Field(
        ...,
        description="Fixed end (invitation cooldown 30 days); null when it lasts until the metric recovers.",
    )
    status: ReportAutomatedDecisionStatus
    lifted_at: datetime | None
    lift_reason: LiftReason | None
    can_appeal: bool = Field(..., description="True while applied and no appeal was filed.")
    appeal_case_id: UUID | None
    appeal_status: ReportCaseStatus | None
    appeal_outcome: ReportAppealOutcome | None

    @classmethod
    def from_dto(cls, dto: AutomatedDecisionDto) -> ReportAutomatedDecisionResponse:
        return cls(
            automated_decision_id=dto.automated_decision_id,
            decision_type=ReportAutomatedDecisionType(dto.decision_type),
            title=dto.title,
            explanation=dto.explanation,
            metric=ReportAutomatedDecisionMetric.from_dto(dto.metric),
            how_to_lift=dto.how_to_lift,
            subject=None if dto.subject is None else ReportTargetSummary.from_dto(dto.subject),
            applied_at=dto.applied_at,
            ends_at=dto.ends_at,
            status=ReportAutomatedDecisionStatus(dto.status),
            lifted_at=dto.lifted_at,
            lift_reason=None if dto.lift_reason is None else LiftReason(dto.lift_reason),
            can_appeal=dto.can_appeal,
            appeal_case_id=dto.appeal_case_id,
            appeal_status=None
            if dto.appeal_status is None
            else ReportCaseStatus(dto.appeal_status),
            appeal_outcome=(
                None
                if dto.appeal_outcome is None
                else ReportAppealOutcome(dto.appeal_outcome.value)
            ),
        )


class ReportInvitationSpamRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invitation_id: UUID


class ReportGuestTargetType(StrEnum):
    """What a guest may complain about (guests see only Public Events). Trace BRQ-01 R1."""

    EVENT = TargetType.EVENT.value
    PLATFORM = TargetType.PLATFORM.value


class ReportGuestComplaintRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(
        ..., max_length=254, description="Reply address; never shown to anyone except staff."
    )
    target_type: ReportGuestTargetType
    event_id: UUID | None = Field(
        ..., description="Required when target_type is event; a Published Public Event."
    )
    category: ReportCategoryCode
    description: str = Field(..., min_length=20, max_length=1000)
    happened_offline: bool
    offline_date: date | None

    def to_command(self) -> CreateGuestComplaintCommand:
        return CreateGuestComplaintCommand(
            email=str(self.email),
            target_type=TargetType(self.target_type.value),
            event_id=self.event_id,
            category=Category(self.category.value),
            description=self.description,
            happened_offline=self.happened_offline,
            offline_date=self.offline_date,
        )


class ReportGuestComplaintResponse(BaseModel):
    """Acknowledgment shown on the web form (R2). The case id is not returned to guests."""

    model_config = ConfigDict(extra="forbid")

    case_number: str = Field(..., pattern=r"^KZ-\d{4}-\d{6}$")
    created_at: datetime
    due_at: datetime

    @classmethod
    def from_dto(cls, dto: GuestComplaintAckDto) -> ReportGuestComplaintResponse:
        return cls(case_number=dto.case_number, created_at=dto.created_at, due_at=dto.due_at)


class ReportAppealCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_type: ReportAppealSubjectType
    subject_id: UUID = Field(
        ..., description="Case id (case_reply), moderation action id or automated decision id."
    )
    description: str | None = Field(
        ...,
        min_length=20,
        max_length=1000,
        description="Optional context from the user (Q-REPORTS-12); 20-1 000 characters when given.",
    )
    evidence_media_ids: list[UUID] = Field(
        ..., max_length=3, json_schema_extra={"uniqueItems": True}
    )

    @field_validator("evidence_media_ids")
    @classmethod
    def _unique_evidence(cls, value: list[UUID]) -> list[UUID]:
        if len(set(value)) != len(value):
            raise ValueError("items must be unique")
        return value

    def to_command(self) -> CreateAppealCommand:
        return CreateAppealCommand(
            subject_type=AppealSubjectType(self.subject_type.value),
            subject_id=self.subject_id,
            description=self.description,
            evidence_media_ids=tuple(self.evidence_media_ids),
        )


# Contract schemas of reports.admin.yaml; class names match the component names.


class AdminReportTargetType(StrEnum):
    EVENT = TargetType.EVENT.value
    USER = TargetType.USER.value
    AVATAR = TargetType.AVATAR.value
    COVER_PHOTO = TargetType.COVER_PHOTO.value
    MESSAGE = TargetType.MESSAGE.value
    INVITATION = TargetType.INVITATION.value
    PLATFORM = TargetType.PLATFORM.value
    PHOTO = TargetType.PHOTO.value


class AdminReportCaseKind(StrEnum):
    REPORT = "report"
    APPEAL = "appeal"
    GUEST_COMPLAINT = "guest_complaint"
    EVENT_REVIEW = "event_review"
    STAFF_REPORT = "staff_report"


class AdminReportCaseStatus(StrEnum):
    RECEIVED = "received"
    TRIAGED = "triaged"
    DECIDED = "decided"
    ANSWERED = "answered"
    APPEALED = "appealed"
    CLOSED = "closed"


class AdminReportSeverity(StrEnum):
    S1 = "s1"
    S2 = "s2"
    S3 = "s3"
    S4 = "s4"


class AdminReportOutcome(StrEnum):
    ACTION_TAKEN = "action_taken"
    NO_VIOLATION_FOUND = "no_violation_found"


class AdminReportQueueItemKind(StrEnum):
    CASE = QueueItemKind.CASE.value
    CASE_GROUP = QueueItemKind.CASE_GROUP.value
    INVITATION_FILE = QueueItemKind.INVITATION_FILE.value


class AdminReportReviewReason(StrEnum):
    PILOT = EventReviewReason.PILOT.value
    TWO_PERSON = EventReviewReason.TWO_PERSON.value
    GENDER_RESTRICTED = EventReviewReason.GENDER_RESTRICTED.value
    STOP_WORD_AMBIGUOUS = EventReviewReason.STOP_WORD_AMBIGUOUS.value
    STOP_WORD_AUTO_HIDDEN = EventReviewReason.STOP_WORD_AUTO_HIDDEN.value
    POST_REVIEW_FLAGGED = EventReviewReason.POST_REVIEW_FLAGGED.value
    STOP_WORD_MATCH = EventReviewReason.STOP_WORD_MATCH.value


class AdminReportTemplatePurpose(StrEnum):
    REPORTER_REPLY = "reporter_reply"
    APPEAL_REPLY = "appeal_reply"
    INVITATION_FILE_REPLY = "invitation_file_reply"


AdminReportCategoryCode = Annotated[str, Field(pattern=r"^r([1-9]|1[0-7])$")]

# The contract names three purposes; guest complaints share the reporter purpose.
TEMPLATE_PURPOSE_TO_STORED: dict[AdminReportTemplatePurpose, tuple[ReplyTemplatePurpose, ...]] = {
    AdminReportTemplatePurpose.REPORTER_REPLY: (
        ReplyTemplatePurpose.REPORT_REPLY,
        ReplyTemplatePurpose.GUEST_REPLY,
    ),
    AdminReportTemplatePurpose.APPEAL_REPLY: (ReplyTemplatePurpose.APPEAL_DECISION,),
    AdminReportTemplatePurpose.INVITATION_FILE_REPLY: (ReplyTemplatePurpose.INVITATION_FILE,),
}
_STORED_TO_TEMPLATE_PURPOSE = {
    stored: purpose
    for purpose, stored_purposes in TEMPLATE_PURPOSE_TO_STORED.items()
    for stored in stored_purposes
}


class AdminReportStaffRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    display_name: str = Field(..., max_length=40)
    role: Literal["super_admin", "admin", "moderator", "support"]

    @classmethod
    def from_dto(cls, dto: StaffRefDto) -> AdminReportStaffRef:
        return cls(
            user_id=dto.user_id,
            display_name=dto.display_name,
            role=dto.role,  # type: ignore[arg-type]
        )


class AdminReportDeadlines(BaseModel):
    model_config = ConfigDict(extra="forbid")

    created_at: datetime
    legal_due_at: datetime
    target_due_at: datetime | None
    triage_due_at: datetime | None
    deadline_alerted_at: datetime | None
    overdue_at: datetime | None
    is_overdue: bool

    @classmethod
    def from_dto(cls, dto: AdminDeadlinesDto) -> AdminReportDeadlines:
        return cls(
            created_at=dto.created_at,
            legal_due_at=dto.legal_due_at,
            target_due_at=dto.target_due_at,
            triage_due_at=dto.triage_due_at,
            deadline_alerted_at=dto.deadline_alerted_at,
            overdue_at=dto.overdue_at,
            is_overdue=dto.is_overdue,
        )


class AdminReportQueueItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_kind: AdminReportQueueItemKind
    case_id: UUID | None
    case_group_id: UUID | None
    case_number: str | None
    case_kind: AdminReportCaseKind
    title: str = Field(..., max_length=200)
    target_type: AdminReportTargetType
    category: AdminReportCategoryCode | None
    severity: AdminReportSeverity | None
    status: AdminReportCaseStatus
    reports_count: int = Field(..., ge=1)
    deadlines: AdminReportDeadlines
    assignee: AdminReportStaffRef | None
    review_reasons: list[AdminReportReviewReason] = Field(
        ..., description="Why the event is in review; empty for every other case kind."
    )

    @classmethod
    def from_dto(cls, dto: AdminQueueItemDto) -> AdminReportQueueItem:
        return cls(
            item_kind=AdminReportQueueItemKind(dto.item_kind.value),
            case_id=dto.case_id,
            case_group_id=dto.case_group_id,
            case_number=dto.case_number,
            case_kind=AdminReportCaseKind(dto.case_kind.value),
            title=dto.title,
            target_type=AdminReportTargetType(dto.target_type.value),
            category=None if dto.category is None else dto.category.value,
            severity=None if dto.severity is None else AdminReportSeverity(dto.severity.value),
            status=AdminReportCaseStatus(dto.status),
            reports_count=dto.reports_count,
            deadlines=AdminReportDeadlines.from_dto(dto.deadlines),
            assignee=None if dto.assignee is None else AdminReportStaffRef.from_dto(dto.assignee),
            review_reasons=[AdminReportReviewReason(r.value) for r in dto.review_reasons],
        )


class AdminReportQueueItemPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminReportQueueItem]
    pagination: PaginationMeta


def admin_report_queue_page_response(
    page: AdminQueuePageDto, params: PaginationParams
) -> AdminReportQueueItemPageResponse:
    built = build_admin_page(
        [AdminReportQueueItem.from_dto(item) for item in page.items], params, page.total_items
    )
    return AdminReportQueueItemPageResponse(items=built.items, pagination=built.pagination)


class AdminReportCaseListItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: UUID
    case_number: str
    case_group_id: UUID | None
    kind: AdminReportCaseKind
    status: AdminReportCaseStatus
    outcome: AdminReportOutcome | None
    category: AdminReportCategoryCode | None
    severity: AdminReportSeverity | None
    target_type: AdminReportTargetType
    target_id: UUID | None
    target_title: str = Field(..., max_length=200)
    reporter: PersonRef | None
    target_owner: PersonRef | None
    is_bad_faith: bool
    created_at: datetime
    due_at: datetime

    @classmethod
    def from_dto(cls, dto: AdminCaseListItemDto) -> AdminReportCaseListItem:
        return cls(
            case_id=dto.case_id,
            case_number=dto.case_number,
            case_group_id=dto.case_group_id,
            kind=AdminReportCaseKind(dto.kind.value),
            status=AdminReportCaseStatus(dto.status),
            outcome=None if dto.outcome is None else AdminReportOutcome(dto.outcome.value),
            category=None if dto.category is None else dto.category.value,
            severity=None if dto.severity is None else AdminReportSeverity(dto.severity.value),
            target_type=AdminReportTargetType(dto.target_type.value),
            target_id=dto.target_id,
            target_title=dto.target_title,
            reporter=None if dto.reporter is None else PersonRef.from_value(dto.reporter),
            target_owner=(
                None if dto.target_owner is None else PersonRef.from_value(dto.target_owner)
            ),
            is_bad_faith=dto.is_bad_faith,
            created_at=dto.created_at,
            due_at=dto.due_at,
        )


class AdminReportCasePageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminReportCaseListItem]
    pagination: PaginationMeta


def admin_report_case_page_response(
    page: AdminCasePageDto, params: PaginationParams
) -> AdminReportCasePageResponse:
    built = build_admin_page(
        [AdminReportCaseListItem.from_dto(item) for item in page.items], params, page.total_items
    )
    return AdminReportCasePageResponse(items=built.items, pagination=built.pagination)


class AdminAssignableStaffResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    staff_id: UUID
    display_name: str = Field(..., max_length=40)
    role: Literal["moderator", "admin", "super_admin"]

    @classmethod
    def from_dto(cls, dto: AdminAssignableStaffDto) -> AdminAssignableStaffResponse:
        return cls(
            staff_id=dto.staff_id,
            display_name=dto.display_name,
            role=dto.role,  # type: ignore[arg-type]
        )


class AdminAssignableStaffListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminAssignableStaffResponse]

    @classmethod
    def from_dtos(
        cls, dtos: tuple[AdminAssignableStaffDto, ...]
    ) -> AdminAssignableStaffListResponse:
        return cls(items=[AdminAssignableStaffResponse.from_dto(dto) for dto in dtos])


class AdminReportReplyTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_id: UUID
    purpose: AdminReportTemplatePurpose
    outcome: Literal["action_taken", "no_violation_found", "upheld", "rejected"] | None
    title: str = Field(..., max_length=120)
    body: str = Field(..., max_length=4000)

    @classmethod
    def from_dto(cls, dto: AdminReplyTemplateDto) -> AdminReportReplyTemplate:
        return cls(
            template_id=dto.template_id,
            purpose=_STORED_TO_TEMPLATE_PURPOSE[dto.purpose],
            outcome=dto.outcome,  # type: ignore[arg-type]
            title=dto.title,
            body=dto.body,
        )


class AdminReportReplyTemplatePageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminReportReplyTemplate]
    pagination: PaginationMeta


def admin_report_reply_template_page_response(
    page: AdminReplyTemplatePageDto, params: PaginationParams
) -> AdminReportReplyTemplatePageResponse:
    built = build_admin_page(
        [AdminReportReplyTemplate.from_dto(item) for item in page.items], params, page.total_items
    )
    return AdminReportReplyTemplatePageResponse(items=built.items, pagination=built.pagination)


class AdminReportAppealOutcome(StrEnum):
    UPHELD = "upheld"
    REJECTED = "rejected"
    RESOLVED = "resolved"


class AdminReportActionTargetType(StrEnum):
    EVENT = "event"
    USER = "user"
    AVATAR = "avatar"
    COVER_PHOTO = "cover_photo"
    MESSAGE = "message"
    PHOTO = "photo"
    INVITATION = "invitation"


class AdminReportActionType(StrEnum):
    APPROVE_EVENT = "approve_event"
    DECLINE_EVENT = "decline_event"
    HIDE_CONTENT = "hide_content"
    REMOVE_CONTENT = "remove_content"
    HIDE_PROFILE_PHOTO = "hide_profile_photo"
    UNPUBLISH_EVENT = "unpublish_event"
    CANCEL_EVENT = "cancel_event"
    WARN = "warn"
    RESTRICT = "restrict"
    SUSPEND = "suspend"
    BAN = "ban"
    RESTORE = "restore"
    LIFT_AUTOMATED_DECISION = "lift_automated_decision"


class AdminReportRestrictionKind(StrEnum):
    NO_PUBLIC_EVENT_CREATION = "no_public_event_creation"
    APPROVAL_ONLY_JOINING = "approval_only_joining"
    INVITATION_COOLDOWN = "invitation_cooldown"


class AdminReportActionStatus(StrEnum):
    SCHEDULED = "scheduled"
    ACTIVE = "active"
    ENDED = "ended"
    REVERTED = "reverted"


RULE_CODE_PATTERN = r"^(P([1-9]|1[0-9])|R([1-9]|1[0-7]))$"
AdminReportRuleCode = Annotated[str, Field(pattern=RULE_CODE_PATTERN)]


class AdminReportActionResponse(BaseModel):
    """Immutable action record (BRQ-13 4.7 moderationAction, R6)."""

    model_config = ConfigDict(extra="forbid")

    moderation_action_id: UUID
    case_id: UUID | None
    group_id: UUID | None
    actor_kind: Literal["staff", "system"]
    actor: AdminReportStaffRef | None
    action_type: AdminReportActionType
    restriction_kind: AdminReportRestrictionKind | None
    target_type: AdminReportActionTargetType
    target_id: UUID
    subject: PersonRef | None
    rule_code: AdminReportRuleCode | None
    reason: str | None = Field(..., max_length=2000)
    severity: AdminReportSeverity | None
    is_interim: bool
    is_suspected_minor: bool
    age_check_due_at: datetime | None
    age_check_outcome: Literal["confirmed_minor", "refuted", "expired"] | None
    starts_at: datetime
    ends_at: datetime | None
    appeal_until: datetime | None
    reverts_action_id: UUID | None
    reverted_by_action_id: UUID | None
    automated_decision_id: UUID | None
    evidence_ref: str | None = Field(..., max_length=500)
    authority_order_ref: str | None = Field(..., max_length=200)
    expected_target_state: EventState | None
    review_round: int | None = Field(..., ge=1)
    restore_reason: LiftReason | None
    rejected_at: datetime | None
    rejection_reason: Literal["state_changed", "review_round_changed", "already_applied"] | None
    status: AdminReportActionStatus
    created_at: datetime

    @classmethod
    def from_dto(cls, dto: AdminActionDto) -> AdminReportActionResponse:
        action = dto.action
        return cls(
            moderation_action_id=action.id,
            case_id=action.case_id,
            group_id=action.group_id,
            actor_kind=action.actor_kind.value,
            actor=None if dto.actor is None else AdminReportStaffRef.from_dto(dto.actor),
            action_type=AdminReportActionType(action.action_type.value),
            restriction_kind=(
                None
                if action.restriction_kind is None
                else AdminReportRestrictionKind(action.restriction_kind.value)
            ),
            target_type=AdminReportActionTargetType(action.target_type.value),
            target_id=action.target_id,
            subject=None if dto.subject is None else PersonRef.from_value(dto.subject),
            rule_code=action.rule_code,
            reason=action.reason,
            severity=None
            if action.severity is None
            else AdminReportSeverity(action.severity.value),
            is_interim=action.is_interim,
            is_suspected_minor=action.is_suspected_minor,
            age_check_due_at=action.age_check_due_at,
            age_check_outcome=action.age_check_outcome,  # type: ignore[arg-type]
            starts_at=action.starts_at,
            ends_at=action.ends_at,
            appeal_until=action.appeal_until,
            reverts_action_id=action.reverts_action_id,
            reverted_by_action_id=action.reverted_by_action_id,
            automated_decision_id=action.automated_decision_id,
            evidence_ref=action.evidence_ref,
            authority_order_ref=action.authority_order_ref,
            expected_target_state=(
                None
                if action.expected_target_state is None
                else EventState(action.expected_target_state)
            ),
            review_round=action.review_round,
            restore_reason=(
                None if action.restore_reason is None else LiftReason(action.restore_reason.value)
            ),
            rejected_at=action.rejected_at,
            rejection_reason=action.rejection_reason,  # type: ignore[arg-type]
            status=AdminReportActionStatus(dto.status),
            created_at=action.created_at,
        )


class AdminReportActionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: UUID | None = Field(
        ..., description="Required unless authority_order_ref is set (A8)."
    )
    action_type: AdminReportActionType
    target_type: AdminReportActionTargetType
    target_id: UUID = Field(..., description="Media id for avatar, cover_photo and photo targets.")
    # oneOf [AdminReportRuleCode, null] as in the contract (a plain union renders a type list).
    rule_code: Annotated[
        AdminReportRuleCode | None,
        WithJsonSchema(
            {
                "oneOf": [
                    {"type": "string", "pattern": RULE_CODE_PATTERN},
                    {"type": "null"},
                ]
            }
        ),
    ] = Field(
        ...,
        description=(
            "Required for every type except `approve_event` and `restore`, where it may be null "
            "(Decision D-34, DECISIONS.md); missing where required → ADMIN_REPORT_RULE_REQUIRED. "
            "Trace BRQ-13 S2 step 2, AC6."
        ),
    )
    reason: str | None = Field(
        ...,
        min_length=1,
        max_length=2000,
        description=(
            "The facts relied on, shown to the subject in N11 (BRQ-11 R3). Required for every "
            "type except `approve_event` and `restore`, where it may be null (Decision D-34); "
            "missing where required → ADMIN_REPORT_RULE_REQUIRED."
        ),
    )
    severity: AdminReportSeverity | None
    restriction_kind: AdminReportRestrictionKind | None = Field(
        ..., description="Required for restrict."
    )
    duration_days: int | None = Field(
        ...,
        ge=7,
        le=90,
        description="restrict 7–30, suspend 7–90; null for other types (S2 step 1).",
    )
    is_interim: bool
    is_suspected_minor: bool = Field(
        ..., description="Only with suspend (A7); starts the 7-day age check."
    )
    reverts_action_id: UUID | None
    automated_decision_id: UUID | None
    evidence_ref: str | None = Field(..., max_length=500)
    authority_order_ref: str | None = Field(..., max_length=200)
    expected_target_state: EventState | None = Field(
        ...,
        description=(
            "Required when target_type = event; the event state the moderator saw (adversary F8)."
        ),
    )
    review_round: int | None = Field(
        ...,
        ge=1,
        description=(
            "Required for approve_event / decline_event; the review round of the event_review case."
        ),
    )
    restore_reason: LiftReason | None = Field(
        default=None,
        description=(
            "restore / lift_automated_decision only: `appeal_upheld` when it answers an upheld "
            "appeal, otherwise `moderator_lifted`; other values are refused (AD-17)."
        ),
    )

    def to_command(self) -> CreateAdminActionCommand:
        return CreateAdminActionCommand(
            case_id=self.case_id,
            action_type=ActionType(self.action_type.value),
            target_type=TargetType(self.target_type.value),
            target_id=self.target_id,
            rule_code=self.rule_code,
            reason=self.reason,
            severity=None if self.severity is None else Severity(self.severity.value),
            restriction_kind=(
                None
                if self.restriction_kind is None
                else RestrictionKind(self.restriction_kind.value)
            ),
            duration_days=self.duration_days,
            is_interim=self.is_interim,
            is_suspected_minor=self.is_suspected_minor,
            reverts_action_id=self.reverts_action_id,
            automated_decision_id=self.automated_decision_id,
            evidence_ref=self.evidence_ref,
            authority_order_ref=self.authority_order_ref,
            expected_target_state=(
                None if self.expected_target_state is None else self.expected_target_state.value
            ),
            review_round=self.review_round,
            restore_reason=(
                None if self.restore_reason is None else DomainLiftReason(self.restore_reason.value)
            ),
        )


class AdminReportActionPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminReportActionResponse]
    pagination: PaginationMeta


def admin_report_action_page_response(
    page: AdminActionPageDto, params: PaginationParams
) -> AdminReportActionPageResponse:
    built = build_admin_page(
        [AdminReportActionResponse.from_dto(item) for item in page.items], params, page.total_items
    )
    return AdminReportActionPageResponse(items=built.items, pagination=built.pagination)


class AdminReportCaseRegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["guest_complaint", "staff_report"]
    reporter_email: EmailStr | None = Field(
        ..., max_length=254, description="Required for guest_complaint, null for staff_report."
    )
    received_at: datetime = Field(
        ..., description="When the e-mail arrived; not in the future. For staff_report, now."
    )
    target_type: AdminReportTargetType
    target_id: UUID | None
    category: AdminReportCategoryCode
    description: str = Field(..., min_length=20, max_length=1000)

    def to_command(self) -> RegisterAdminCaseCommand:
        return RegisterAdminCaseCommand(
            kind=CaseKind(self.kind),
            reporter_email=None if self.reporter_email is None else str(self.reporter_email),
            received_at=self.received_at,
            target_type=TargetType(self.target_type.value),
            target_id=self.target_id,
            category=Category(self.category),
            description=self.description,
        )


class AdminReportCaseRegisteredResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: UUID
    case_number: str
    due_at: datetime

    @classmethod
    def from_dto(cls, dto: AdminCaseRegisteredDto) -> AdminReportCaseRegisteredResponse:
        return cls(case_id=dto.case_id, case_number=dto.case_number, due_at=dto.due_at)


class AdminReportCategory(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: AdminReportCategoryCode
    name: str = Field(..., description="Localized for Accept-Language.")


class AdminReportTargetSnapshot(BaseModel):
    """The target as it was at submission (BRQ-11 S1 step 3, A7; BRQ-13 S1 step 3)."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., max_length=200)
    payload: dict[str, Any]
    images: list[MediaImage]
    captured_at: datetime
    is_removed: bool


class AdminReportTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_type: AdminReportTargetType
    target_id: UUID | None
    owner: PersonRef | None
    snapshot: AdminReportTargetSnapshot | None


class AdminReportPartyHistory(BaseModel):
    """Prior cases of one party (S1 step 3)."""

    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    reports_filed: int = Field(..., ge=0)
    reports_filed_bad_faith: int = Field(..., ge=0)
    cases_against: int = Field(..., ge=0)
    actions_last_12_months: int = Field(..., ge=0)
    recent_cases: list[AdminReportCaseListItem] = Field(..., max_length=10)

    @classmethod
    def from_dto(cls, dto: AdminPartyHistoryDto) -> AdminReportPartyHistory:
        history = dto.history
        return cls(
            user_id=history.user_id,
            reports_filed=history.reports_filed,
            reports_filed_bad_faith=history.reports_filed_bad_faith,
            cases_against=history.cases_against,
            actions_last_12_months=history.actions_last_12_months,
            recent_cases=[AdminReportCaseListItem.from_dto(item) for item in dto.recent_cases],
        )


class AdminReportSeverityGuidance(BaseModel):
    """R5 repetition rule: two actions of the same level within 12 months raise the next case
    one level. Advisory; staff set the severity at triage. Trace BRQ-13 R5."""

    model_config = ConfigDict(extra="forbid")

    default_severity: AdminReportSeverity | None
    same_level_actions_last_12_months: int = Field(..., ge=0)
    suggested_severity: AdminReportSeverity | None


class AdminReportTimelineEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: AdminReportCaseStatus
    occurred_at: datetime
    actor: AdminReportStaffRef | None


class AdminReportReply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reply_text: str = Field(..., min_length=1, max_length=4000)
    replied_at: datetime
    replied_by: AdminReportStaffRef
    appeal_until: datetime | None


class AdminReportGroupSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_id: UUID
    kind: Literal["target", "invitation_sender"]
    status: Literal["open", "decided", "replied", "closed"]
    member_count: int = Field(..., ge=1)


class AdminReportAppealSubject(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_type: Literal["case_reply", "moderation_decision", "automated_decision"]
    case_id: UUID | None
    moderation_action_id: UUID | None
    automated_decision_id: UUID | None
    decided_by: AdminReportStaffRef | None = Field(
        ..., description="Who made the appealed decision (A4); null for automated decisions."
    )


class AdminReportPoliceReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    police_report_ref: str = Field(..., min_length=1, max_length=200)
    reported_at: datetime
    note: str | None = Field(..., max_length=1000)

    def to_command(self) -> RecordPoliceReportCommand:
        return RecordPoliceReportCommand(
            police_report_ref=self.police_report_ref,
            reported_at=self.reported_at,
            note=self.note,
        )


class AdminReportPoliceReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    police_report_id: UUID
    case_id: UUID
    police_report_ref: str = Field(..., max_length=200)
    reported_at: datetime
    note: str | None = Field(..., max_length=1000)
    recorded_by: AdminReportStaffRef
    recorded_at: datetime

    @classmethod
    def from_dto(cls, dto: AdminPoliceReportDto) -> AdminReportPoliceReport:
        report = dto.report
        return cls(
            police_report_id=report.id,
            case_id=report.case_id,
            police_report_ref=report.police_report_ref,
            reported_at=report.reported_at,
            note=report.note,
            recorded_by=AdminReportStaffRef.from_dto(dto.recorded_by),
            recorded_at=report.recorded_at,
        )


class AdminReportCaseResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: UUID
    case_number: str
    kind: AdminReportCaseKind
    source: Literal["app", "web_form", "staff_registered", "system"]
    status: AdminReportCaseStatus
    outcome: AdminReportOutcome | None
    appeal_outcome: AdminReportAppealOutcome | None
    category: AdminReportCategory | None
    severity: AdminReportSeverity | None
    triaged_at: datetime | None = Field(
        ...,
        description=(
            "When staff set the severity at triage; null while it is the category default. "
            "A ban on the case needs it."
        ),
    )
    severity_guidance: AdminReportSeverityGuidance
    description: str | None = Field(
        ..., max_length=1000, description="Reporter text; null for one-tap invitation reports."
    )
    happened_offline: bool
    offline_date: date | None
    contact_allowed: bool
    is_depicted_person: bool
    is_bad_faith: bool
    reporter: PersonRef | None
    reporter_email: str | None = Field(..., description="Guest complaints only.")
    target: AdminReportTarget
    evidence: list[MediaImage] = Field(..., max_length=3)
    deadlines: AdminReportDeadlines
    review_due_at: datetime | None
    assignee: AdminReportStaffRef | None
    group: AdminReportGroupSummary | None
    appeal_subject: AdminReportAppealSubject | None
    reply: AdminReportReply | None
    timeline: list[AdminReportTimelineEntry]
    actions: list[AdminReportActionResponse]
    police_reports: list[AdminReportPoliceReport]
    reporter_history: AdminReportPartyHistory | None
    target_owner_history: AdminReportPartyHistory | None

    @classmethod
    def from_dto(cls, dto: AdminCaseDetailDto) -> AdminReportCaseResponse:
        case = dto.case
        guidance = dto.severity_guidance
        return cls(
            case_id=case.id,
            case_number=case.case_number,
            kind=AdminReportCaseKind(case.kind.value),
            source=case.source.value,
            status=AdminReportCaseStatus(case.status.value),
            outcome=None if case.outcome is None else AdminReportOutcome(case.outcome.value),
            appeal_outcome=(
                None
                if case.appeal_outcome is None
                else AdminReportAppealOutcome(case.appeal_outcome.value)
            ),
            category=(
                None
                if case.category is None or dto.category_name is None
                else AdminReportCategory(code=case.category.value, name=dto.category_name)
            ),
            severity=None if case.severity is None else AdminReportSeverity(case.severity.value),
            triaged_at=case.triaged_at,
            severity_guidance=AdminReportSeverityGuidance(
                default_severity=_admin_severity(guidance.default_severity),
                same_level_actions_last_12_months=guidance.same_level_actions_last_12_months,
                suggested_severity=_admin_severity(guidance.suggested_severity),
            ),
            description=case.description,
            happened_offline=case.happened_offline,
            offline_date=case.offline_date,
            contact_allowed=case.contact_allowed,
            is_depicted_person=case.is_depicted_person,
            is_bad_faith=case.is_bad_faith,
            reporter=None if dto.reporter is None else PersonRef.from_value(dto.reporter),
            reporter_email=case.reporter_email,
            target=AdminReportTarget(
                target_type=AdminReportTargetType(case.target_type.value),
                target_id=case.target_id,
                owner=None if dto.target_owner is None else PersonRef.from_value(dto.target_owner),
                snapshot=(
                    None
                    if case.snapshot is None
                    else AdminReportTargetSnapshot(
                        title=localized_target_title(case.target_type, case.snapshot.title)[:200],
                        payload=dict(case.snapshot.payload),
                        images=[MediaImage.from_value(image) for image in dto.snapshot_images],
                        captured_at=case.snapshot.captured_at,
                        is_removed=dto.is_target_removed,
                    )
                ),
            ),
            evidence=[MediaImage.from_value(image) for image in dto.evidence],
            deadlines=AdminReportDeadlines.from_dto(dto.deadlines),
            review_due_at=case.review_due_at,
            assignee=None if dto.assignee is None else AdminReportStaffRef.from_dto(dto.assignee),
            group=(
                None
                if case.group is None
                else AdminReportGroupSummary(
                    group_id=case.group.id,
                    kind=case.group.kind.value,
                    status=case.group.status.value,
                    member_count=case.group.member_count,
                )
            ),
            appeal_subject=(
                None
                if case.appeal_subject is None
                else AdminReportAppealSubject(
                    subject_type=case.appeal_subject.subject_type.value,
                    case_id=case.appeal_subject.case_id,
                    moderation_action_id=case.appeal_subject.moderation_action_id,
                    automated_decision_id=case.appeal_subject.automated_decision_id,
                    decided_by=(
                        None
                        if dto.appeal_decided_by is None
                        else AdminReportStaffRef.from_dto(dto.appeal_decided_by)
                    ),
                )
            ),
            reply=_admin_reply(dto),
            timeline=[
                AdminReportTimelineEntry(
                    status=AdminReportCaseStatus(entry.status),
                    occurred_at=entry.occurred_at,
                    actor=None
                    if entry.actor is None
                    else AdminReportStaffRef.from_dto(entry.actor),
                )
                for entry in dto.timeline
            ],
            actions=[AdminReportActionResponse.from_dto(action) for action in dto.actions],
            police_reports=[
                AdminReportPoliceReport.from_dto(report) for report in dto.police_reports
            ],
            reporter_history=(
                None
                if dto.reporter_history is None
                else AdminReportPartyHistory.from_dto(dto.reporter_history)
            ),
            target_owner_history=(
                None
                if dto.target_owner_history is None
                else AdminReportPartyHistory.from_dto(dto.target_owner_history)
            ),
        )


def _admin_severity(severity: Severity | None) -> AdminReportSeverity | None:
    return None if severity is None else AdminReportSeverity(severity.value)


def _admin_reply(dto: AdminCaseDetailDto) -> AdminReportReply | None:
    case = dto.case
    if case.reply_text is None or case.replied_at is None or dto.replied_by is None:
        return None
    return AdminReportReply(
        reply_text=case.reply_text,
        replied_at=case.replied_at,
        replied_by=AdminReportStaffRef.from_dto(dto.replied_by),
        appeal_until=case.appeal_until,
    )


class AdminReportTriageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    severity: AdminReportSeverity
    note: str | None = Field(..., max_length=1000)


class AdminReportReplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: AdminReportOutcome
    template_id: UUID
    reply_text: str = Field(
        ...,
        min_length=1,
        max_length=4000,
        description="The template text as completed by the moderator, in the reporter's language.",
    )
    apply_to_group: bool
    is_bad_faith: bool

    def to_command(self) -> ReplyToCaseCommand:
        return ReplyToCaseCommand(
            outcome=CaseOutcome(self.outcome.value),
            template_id=self.template_id,
            reply_text=self.reply_text,
            apply_to_group=self.apply_to_group,
            is_bad_faith=self.is_bad_faith,
        )


class AdminReportAppealDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    appeal_outcome: Literal["upheld", "rejected"]
    rule_code: AdminReportRuleCode
    reason: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        description="Facts relied on; used for the restore / lift action when upheld.",
    )
    template_id: UUID
    reply_text: str = Field(..., min_length=1, max_length=4000)

    def to_command(self) -> DecideAppealCommand:
        return DecideAppealCommand(
            appeal_outcome=AppealOutcome(self.appeal_outcome),
            rule_code=self.rule_code,
            reason=self.reason,
            template_id=self.template_id,
            reply_text=self.reply_text,
        )


class AdminReportAssignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assignee_staff_id: UUID | None = Field(
        ...,
        description="A staff member with role moderator, admin or super_admin; null unassigns.",
    )


class AdminReportAgeCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["confirmed_minor", "refuted"]
    rule_code: AdminReportRuleCode
    reason: str = Field(..., min_length=1, max_length=2000)
    evidence_ref: str | None = Field(..., max_length=500)

    def to_command(self) -> ResolveAgeCheckCommand:
        return ResolveAgeCheckCommand(
            outcome=AgeCheckOutcome(self.outcome),
            rule_code=self.rule_code,
            reason=self.reason,
            evidence_ref=self.evidence_ref,
        )


class AdminReportAutomatedDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    automated_decision_id: UUID
    user_id: UUID
    decision_type: Literal["approval_only_joining", "invitation_cooldown", "event_auto_hide"]
    subject_id: UUID | None
    metric_name: str = Field(..., max_length=40)
    metric_value: int
    threshold: int
    unit: Literal["percent", "count"]
    status: Literal["applied", "lifted"]
    applied_at: datetime
    ends_at: datetime | None
    lifted_at: datetime | None
    lift_reason: LiftReason | None

    @classmethod
    def from_record(cls, record: AdminAutomatedDecisionRecord) -> AdminReportAutomatedDecision:
        return cls(
            automated_decision_id=record.id,
            user_id=record.user_id,
            decision_type=record.decision_type.value,
            subject_id=record.subject_id,
            metric_name=record.metric_name,
            metric_value=record.metric_value,
            threshold=record.threshold,
            unit=record.unit,  # type: ignore[arg-type]
            status=record.status.value,
            applied_at=record.applied_at,
            ends_at=record.ends_at,
            lifted_at=record.lifted_at,
            lift_reason=None
            if record.lift_reason is None
            else LiftReason(record.lift_reason.value),
        )


class AdminReportAutomatedDecisionPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminReportAutomatedDecision]
    pagination: PaginationMeta


def admin_report_automated_decision_page_response(
    page: AdminAutomatedDecisionPageDto, params: PaginationParams
) -> AdminReportAutomatedDecisionPageResponse:
    built = build_admin_page(
        [AdminReportAutomatedDecision.from_record(item) for item in page.items],
        params,
        page.total_items,
    )
    return AdminReportAutomatedDecisionPageResponse(items=built.items, pagination=built.pagination)


class AdminReportInvitationFileReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: UUID
    case_number: str
    reporter: PersonRef | None = Field(
        ..., description="Visible to staff only; never to the sender (R15)."
    )
    invitation_id: UUID
    event: EventRef | None
    created_at: datetime
    due_at: datetime = Field(
        ..., description="20 calendar days from this reporter's own report (R15, A24)."
    )
    status: AdminReportCaseStatus


class AdminReportCooldown(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cooldown_id: UUID
    source: Literal["automated", "moderator"]
    active: bool
    applied_at: datetime
    until: datetime


class AdminReportSenderHistory(BaseModel):
    """From invitations `InvitationAdminReader.get_sender_history`. Trace BRQ-13 S9 step 2."""

    model_config = ConfigDict(extra="forbid")

    sent_total: int = Field(..., ge=0)
    sent_last_30_days: int = Field(..., ge=0)
    reported_last_30_days: int = Field(..., ge=0)
    cooldowns: list[AdminReportCooldown]


class AdminReportInvitationFileResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_id: UUID
    status: Literal["open", "decided", "replied", "closed"]
    decision: Literal["no_violation", "warning", "invitation_cooldown"] | None
    sender: PersonRef
    opened_at: datetime
    decided_at: datetime | None
    closed_at: datetime | None
    nearest_due_at: datetime
    is_overdue: bool
    reports: list[AdminReportInvitationFileReport]
    sender_history: AdminReportSenderHistory
    earlier_restrictions: list[AdminReportActionResponse]

    @classmethod
    def from_dto(cls, dto: InvitationFileDto) -> AdminReportInvitationFileResponse:
        file = dto.file
        history = dto.sender_history
        return cls(
            group_id=file.id,
            status=file.status.value,
            decision=_file_decision(file.decision),
            sender=PersonRef.from_value(dto.sender),
            opened_at=file.opened_at,
            decided_at=file.decided_at,
            closed_at=file.closed_at,
            nearest_due_at=file.nearest_due_at,
            is_overdue=dto.is_overdue,
            reports=[
                AdminReportInvitationFileReport(
                    case_id=item.report.case_id,
                    case_number=item.report.case_number,
                    reporter=None if item.reporter is None else PersonRef.from_value(item.reporter),
                    invitation_id=item.report.invitation_id,
                    event=None if item.event is None else EventRef.from_value(item.event),
                    created_at=item.report.created_at,
                    due_at=item.report.due_at,
                    status=AdminReportCaseStatus(item.report.status.value),
                )
                for item in dto.reports
            ],
            sender_history=AdminReportSenderHistory(
                sent_total=history.sent_total,
                sent_last_30_days=history.sent_last_30_days,
                reported_last_30_days=history.reported_last_30_days,
                cooldowns=[
                    AdminReportCooldown(
                        cooldown_id=cooldown.cooldown_id,
                        source=cooldown.source,  # type: ignore[arg-type]
                        active=cooldown.is_active,
                        applied_at=cooldown.applied_at,
                        until=cooldown.until,
                    )
                    for cooldown in history.cooldowns
                ],
            ),
            earlier_restrictions=[
                AdminReportActionResponse.from_dto(action) for action in dto.earlier_restrictions
            ],
        )


def _file_decision(
    decision: GroupDecision | None,
) -> Literal["no_violation", "warning", "invitation_cooldown"] | None:
    if decision is GroupDecision.NO_VIOLATION:
        return "no_violation"
    if decision is GroupDecision.WARNING:
        return "warning"
    if decision is GroupDecision.INVITATION_COOLDOWN:
        return "invitation_cooldown"
    return None


class AdminReportInvitationFileResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["no_violation", "warning", "invitation_cooldown"]
    # oneOf [AdminReportRuleCode, null] as in the contract (a plain union renders a type list).
    rule_code: Annotated[
        AdminReportRuleCode | None,
        WithJsonSchema(
            {
                "oneOf": [
                    {"type": "string", "pattern": RULE_CODE_PATTERN},
                    {"type": "null"},
                ]
            }
        ),
    ] = Field(..., description="Required for warning and invitation_cooldown.")
    reason: str | None = Field(
        ...,
        max_length=2000,
        description="Facts for N11 to the sender; required with a measure. Names no reporter.",
    )
    cooldown_days: int | None = Field(..., ge=7, le=30)
    template_id: UUID = Field(
        ...,
        description="Reply template (purpose invitation_file_reply) sent to every reporter.",
    )

    def to_command(self) -> ResolveInvitationFileCommand:
        return ResolveInvitationFileCommand(
            decision=GroupDecision(self.decision),
            rule_code=self.rule_code,
            reason=self.reason,
            cooldown_days=self.cooldown_days,
            template_id=self.template_id,
        )


class AdminReportStopWordLanguage(StrEnum):
    RU = "ru"
    KK = "kk"
    EN = "en"


class AdminReportStopWordSeverity(StrEnum):
    """Trace BRQ-04 S5 steps 2–3."""

    CLEAR = "clear"
    AMBIGUOUS = "ambiguous"


class AdminReportStopWord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stop_word_id: UUID
    term: str = Field(..., min_length=1, max_length=100)
    language: AdminReportStopWordLanguage
    severity: AdminReportStopWordSeverity
    state: Literal["active", "archived"]
    added_by: AdminReportStaffRef
    added_at: datetime
    updated_by: AdminReportStaffRef | None
    updated_at: datetime | None
    archived_at: datetime | None

    @classmethod
    def from_dto(cls, dto: AdminStopWordDto) -> AdminReportStopWord:
        word = dto.word
        return cls(
            stop_word_id=word.id,
            term=word.term,
            language=AdminReportStopWordLanguage(word.language.value),
            severity=AdminReportStopWordSeverity(word.severity.value),
            state="archived" if word.is_archived else "active",
            added_by=AdminReportStaffRef.from_dto(dto.added_by),
            added_at=word.added_at,
            updated_by=None
            if dto.updated_by is None
            else AdminReportStaffRef.from_dto(dto.updated_by),
            updated_at=word.updated_at,
            archived_at=word.archived_at,
        )


class AdminReportStopWordPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminReportStopWord]
    pagination: PaginationMeta


def admin_report_stop_word_page_response(
    page: AdminStopWordPageDto, params: PaginationParams
) -> AdminReportStopWordPageResponse:
    built = build_admin_page(
        [AdminReportStopWord.from_dto(item) for item in page.items], params, page.total_items
    )
    return AdminReportStopWordPageResponse(items=built.items, pagination=built.pagination)


def _strip_term(value: Any) -> Any:
    """The length limits apply to the trimmed term (the use case stores it trimmed)."""
    return value.strip() if isinstance(value, str) else value


class AdminReportStopWordCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    term: str = Field(..., min_length=1, max_length=100)
    language: AdminReportStopWordLanguage
    severity: AdminReportStopWordSeverity

    @field_validator("term", mode="before")
    @classmethod
    def _trim_term(cls, value: Any) -> Any:
        return _strip_term(value)

    def to_command(self) -> CreateStopWordCommand:
        return CreateStopWordCommand(
            term=self.term,
            language=StopWordLanguage(self.language.value),
            severity=StopWordSeverity(self.severity.value),
        )


class AdminReportStopWordUpdateRequest(BaseModel):
    """At least one property; a property is never null (`minProperties: 1`)."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"minProperties": 1})

    term: str | SkipJsonSchema[None] = Field(None, min_length=1, max_length=100)
    severity: AdminReportStopWordSeverity | SkipJsonSchema[None] = None
    reason: str | SkipJsonSchema[None] = Field(None, min_length=5, max_length=1000)

    @field_validator("term", "severity", "reason", mode="before")
    @classmethod
    def _not_null(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("value must not be null")
        return value

    @field_validator("term", mode="before")
    @classmethod
    def _trim_term(cls, value: Any) -> Any:
        return _strip_term(value)

    @model_validator(mode="after")
    def _any_field(self) -> AdminReportStopWordUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("at_least_one_field_required")
        return self

    def to_command(self) -> UpdateStopWordCommand:
        return UpdateStopWordCommand(
            term=self.term,
            severity=None if self.severity is None else StopWordSeverity(self.severity.value),
            reason=self.reason,
        )


class AdminReportReasonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(..., min_length=5, max_length=1000)
