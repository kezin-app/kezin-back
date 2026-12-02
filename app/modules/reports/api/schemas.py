from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.common.pagination.schemas import PaginationMeta
from app.common.responses.person_ref import MediaImage
from app.modules.reports.application.dto import (
    AppealSubjectDto,
    AutomatedDecisionDto,
    AutomatedDecisionMetricDto,
    CaseReplyDto,
    CaseTargetDto,
    CaseTimelineEntryDto,
    CreateAppealCommand,
    CreateGuestComplaintCommand,
    CreateReportCommand,
    DecisionRuleDto,
    GuestComplaintAckDto,
    ReportCaseDto,
    ReportCategoryDto,
    ReportCategoryPageDto,
    ReportDecisionDto,
)
from app.modules.reports.domain.enums import (
    AppealOutcome,
    AppealSubjectType,
    CaseOutcome,
    Category,
    TargetType,
)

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
