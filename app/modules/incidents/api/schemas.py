from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.common.clock import utc_now
from app.common.json_text import unstorable_text_reason
from app.common.localization.service import translate
from app.common.pagination.schemas import PaginationMeta
from app.modules.incidents.application.dto import (
    AuthorityNoticeDto,
    CloseIncidentCommand,
    CreateIncidentCommand,
    IncidentDto,
    IncidentPageDto,
    IncidentStepDto,
    IncidentSummaryDto,
    IncidentUserNoticeDto,
    NotifyUsersCommand,
    RecordStepCommand,
    StaffRefDto,
)
from app.modules.incidents.domain.entities import NoticeTexts
from app.modules.incidents.domain.enums import (
    IncidentClassification,
    IncidentStatus,
    IncidentStepKind,
)
from app.modules.incidents.domain.enums import NoticeAudience as DomainNoticeAudience
from app.modules.incidents.domain.enums import NoticeChannel as DomainNoticeChannel
from app.modules.incidents.domain.rules.checklist import ChecklistItem

# Contract schemas of incidents.admin.yaml; class names match the component names. Incident
# text may hold third-party personal data: it is returned to staff only and never logged.


def _storable(value: str | list[str] | None) -> str | list[str] | None:
    """Refuse text PostgreSQL cannot store (a NUL character, invalid Unicode) as a validation
    error (422) instead of failing the insert with a 500 (story 23-8). The message names the
    reason only, never the text."""
    for text in [value] if isinstance(value, str) else value or []:
        reason = unstorable_text_reason(text)
        if reason is not None:
            raise ValueError(f"text holds {reason}")
    return value


class AdminIncidentStatus(StrEnum):
    """Trace BRQ-13 4.6 Incident."""

    OPEN = "open"
    CONTAINED = "contained"
    AUTHORITY_NOTIFIED = "authority_notified"
    USERS_NOTIFIED = "users_notified"
    REMEDIATED = "remediated"
    CLOSED = "closed"


class AdminIncidentClassification(StrEnum):
    UNDETERMINED = "undetermined"
    PERSONAL_DATA_BREACH = "personal_data_breach"
    NOT_PERSONAL_DATA_BREACH = "not_personal_data_breach"


class AdminIncidentStepKind(StrEnum):
    CONTAIN = "contain"
    ASSESS = "assess"
    NOTIFY_AUTHORITY = "notify_authority"
    NOTIFY_USERS = "notify_users"
    REMEDIATE = "remediate"
    DOCUMENT = "document"
    NOTE = "note"


ChecklistKind = Literal[
    "contain", "assess", "notify_authority", "notify_users", "remediate", "document"
]
NoticeAudience = Literal["listed_users", "all_active_users"]
NoticeChannel = Literal["in_app", "push", "sms"]
ListEntry = Annotated[str, Field(min_length=1, max_length=100)]
StoredListEntry = Annotated[str, Field(max_length=100)]


class AdminIncidentStaffRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    display_name: str = Field(..., max_length=40)

    @classmethod
    def from_dto(cls, dto: StaffRefDto) -> AdminIncidentStaffRef:
        name = translate("deleted_user") if dto.is_deleted else dto.display_name
        return cls(user_id=dto.user_id, display_name=name[:40])


class AdminIncidentStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_id: UUID
    kind: AdminIncidentStepKind
    done_at: datetime
    note: str | None = Field(..., max_length=4000)
    evidence_ref: str | None = Field(..., max_length=500)
    classification: AdminIncidentClassification | None
    recorded_by: AdminIncidentStaffRef
    recorded_at: datetime

    @classmethod
    def from_dto(cls, dto: IncidentStepDto) -> AdminIncidentStep:
        return cls(
            step_id=dto.step_id,
            kind=AdminIncidentStepKind(dto.kind.value),
            done_at=dto.done_at,
            note=dto.note,
            evidence_ref=dto.evidence_ref,
            classification=(
                AdminIncidentClassification(dto.classification.value)
                if dto.classification is not None
                else None
            ),
            recorded_by=AdminIncidentStaffRef.from_dto(dto.recorded_by),
            recorded_at=dto.recorded_at,
        )


class AdminIncidentChecklistItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: ChecklistKind
    done: bool
    done_at: datetime | None

    @classmethod
    def from_item(cls, item: ChecklistItem) -> AdminIncidentChecklistItem:
        return cls(
            kind=item.kind.value,  # type: ignore[arg-type]
            done=item.done,
            done_at=item.done_at,
        )


class AdminIncidentUserNotice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notice_id: UUID
    audience: NoticeAudience
    recipients_count: int = Field(..., ge=0)
    channels: list[NoticeChannel]
    sent_at: datetime
    sent_by: AdminIncidentStaffRef

    @classmethod
    def from_dto(cls, dto: IncidentUserNoticeDto) -> AdminIncidentUserNotice:
        return cls(
            notice_id=dto.notice_id,
            audience=dto.audience.value,
            recipients_count=dto.recipients_count,
            channels=[channel.value for channel in dto.channels],
            sent_at=dto.sent_at,
            sent_by=AdminIncidentStaffRef.from_dto(dto.sent_by),
        )


class AdminIncidentSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    incident_id: UUID
    incident_number: str = Field(..., pattern=r"^INC-\d{4}-\d{3}$")
    status: AdminIncidentStatus
    classification: AdminIncidentClassification
    discovered_at: datetime
    authority_due_at: datetime
    is_authority_overdue: bool
    title: str = Field(..., max_length=200)
    closed_at: datetime | None

    @classmethod
    def from_dto(cls, dto: IncidentSummaryDto) -> AdminIncidentSummary:
        return cls(
            incident_id=dto.incident_id,
            incident_number=dto.incident_number,
            status=AdminIncidentStatus(dto.status.value),
            classification=AdminIncidentClassification(dto.classification.value),
            discovered_at=dto.discovered_at,
            authority_due_at=dto.authority_due_at,
            is_authority_overdue=dto.is_authority_overdue,
            title=dto.title,
            closed_at=dto.closed_at,
        )


class AdminIncidentPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminIncidentSummary]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: IncidentPageDto) -> AdminIncidentPageResponse:
        return cls(
            items=[AdminIncidentSummary.from_dto(item) for item in dto.items],
            pagination=dto.pagination,
        )


class AdminIncidentResponse(BaseModel):
    """Trace BRQ-13 4.7 incident, R10."""

    model_config = ConfigDict(extra="forbid")

    incident_id: UUID
    incident_number: str = Field(..., pattern=r"^INC-\d{4}-\d{3}$")
    status: AdminIncidentStatus
    classification: AdminIncidentClassification
    title: str = Field(..., max_length=200)
    description: str = Field(..., max_length=4000)
    discovered_at: datetime
    registered_at: datetime
    registered_by: AdminIncidentStaffRef
    responsible_person: str = Field(..., max_length=200)
    systems: list[StoredListEntry]
    data_categories: list[StoredListEntry]
    subjects_count_estimate: int | None = Field(..., ge=0)
    consequences: str | None = Field(..., max_length=4000)
    authority_due_at: datetime
    alerted_75_at: datetime | None
    is_authority_overdue: bool
    authority_notified_at: datetime | None
    users_notified_at: datetime | None
    root_cause: str | None = Field(..., max_length=4000)
    fix: str | None = Field(..., max_length=4000)
    not_breach_justification: str | None = Field(..., max_length=4000)
    closed_at: datetime | None
    closed_by: AdminIncidentStaffRef | None
    checklist: list[AdminIncidentChecklistItem]
    steps: list[AdminIncidentStep]
    user_notices: list[AdminIncidentUserNotice]

    @classmethod
    def from_dto(cls, dto: IncidentDto) -> AdminIncidentResponse:
        return cls(
            incident_id=dto.incident_id,
            incident_number=dto.incident_number,
            status=AdminIncidentStatus(dto.status.value),
            classification=AdminIncidentClassification(dto.classification.value),
            title=dto.title,
            description=dto.description,
            discovered_at=dto.discovered_at,
            registered_at=dto.registered_at,
            registered_by=AdminIncidentStaffRef.from_dto(dto.registered_by),
            responsible_person=dto.responsible_person,
            systems=list(dto.systems),
            data_categories=list(dto.data_categories),
            subjects_count_estimate=dto.subjects_count_estimate,
            consequences=dto.consequences,
            authority_due_at=dto.authority_due_at,
            alerted_75_at=dto.alerted_75_at,
            is_authority_overdue=dto.is_authority_overdue,
            authority_notified_at=dto.authority_notified_at,
            users_notified_at=dto.users_notified_at,
            root_cause=dto.root_cause,
            fix=dto.fix,
            not_breach_justification=dto.not_breach_justification,
            closed_at=dto.closed_at,
            closed_by=(
                AdminIncidentStaffRef.from_dto(dto.closed_by) if dto.closed_by is not None else None
            ),
            checklist=[AdminIncidentChecklistItem.from_item(item) for item in dto.checklist],
            steps=[AdminIncidentStep.from_dto(step) for step in dto.steps],
            user_notices=[AdminIncidentUserNotice.from_dto(n) for n in dto.user_notices],
        )


class AdminIncidentCreateRequest(BaseModel):
    """S5 step 1. `discovered_at` must carry its offset and must not be later than the server
    clock (`INCIDENT_DISCOVERED_IN_FUTURE`)."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=3, max_length=200)
    description: str = Field(..., min_length=10, max_length=4000)
    discovered_at: AwareDatetime
    responsible_person: str = Field(..., min_length=2, max_length=200)
    systems: list[ListEntry] = Field(..., min_length=1)
    data_categories: list[ListEntry]
    subjects_count_estimate: int | None = Field(..., ge=0)
    consequences: str | None = Field(..., max_length=4000)

    _storable_texts = field_validator(
        "title",
        "description",
        "responsible_person",
        "systems",
        "data_categories",
        "consequences",
    )(_storable)

    def to_command(self) -> CreateIncidentCommand:
        return CreateIncidentCommand(
            title=self.title,
            description=self.description,
            discovered_at=self.discovered_at,
            responsible_person=self.responsible_person,
            systems=tuple(self.systems),
            data_categories=tuple(self.data_categories),
            subjects_count_estimate=self.subjects_count_estimate,
            consequences=self.consequences,
        )


def status_filter(value: AdminIncidentStatus | None) -> IncidentStatus | None:
    return IncidentStatus(value.value) if value is not None else None


RecordableStepKind = Literal[
    "contain", "assess", "notify_authority", "remediate", "document", "note"
]


class AdminIncidentStepCreateRequest(BaseModel):
    """S5 step 3. `notify_users` is recorded by `admin_incidents_notify_users`; `classification` is
    required with `assess` (`INCIDENT_CLASSIFICATION_REQUIRED`). `done_at` carries its offset and
    is not later than the server clock (it cannot follow `recorded_at`)."""

    model_config = ConfigDict(extra="forbid")

    kind: RecordableStepKind = Field(
        ..., description="notify_users is recorded by admin_incidents_notify_users."
    )
    done_at: AwareDatetime
    note: str | None = Field(..., max_length=4000)
    evidence_ref: str | None = Field(..., max_length=500)
    classification: AdminIncidentClassification | None = Field(
        ..., description="Required with assess."
    )

    _storable_texts = field_validator("note", "evidence_ref")(_storable)

    @field_validator("done_at")
    @classmethod
    def _not_in_future(cls, value: datetime) -> datetime:
        if value > utc_now():
            raise ValueError("done_at is later than the server clock")
        return value

    def to_command(self) -> RecordStepCommand:
        return RecordStepCommand(
            kind=IncidentStepKind(self.kind),
            done_at=self.done_at,
            note=self.note,
            evidence_ref=self.evidence_ref,
            classification=(
                IncidentClassification(self.classification.value)
                if self.classification is not None
                else None
            ),
        )


class AdminIncidentAuthorityNoticeTexts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ru: str
    kk: str


class AdminIncidentAuthorityNoticeResponse(BaseModel):
    """Trace BRQ-13 S5 step 2, R10."""

    model_config = ConfigDict(extra="forbid")

    incident_id: UUID
    operator_name: str
    operator_contact: str
    texts: AdminIncidentAuthorityNoticeTexts
    generated_at: datetime

    @classmethod
    def from_dto(cls, dto: AuthorityNoticeDto) -> AdminIncidentAuthorityNoticeResponse:
        return cls(
            incident_id=dto.incident_id,
            operator_name=dto.operator_name,
            operator_contact=dto.operator_contact,
            texts=AdminIncidentAuthorityNoticeTexts(ru=dto.text_ru, kk=dto.text_kk),
            generated_at=dto.generated_at,
        )


class AdminIncidentNoticeTexts(BaseModel):
    """The user notice in ru, kk and en (BRQ-14 S1.3). All three keys are required; a blank text
    (empty or only whitespace) is refused by the use case with `INCIDENT_NOTICE_TEXT_MISSING`
    rather than here, so the request schema has no `minLength` (D-INC-5-2)."""

    model_config = ConfigDict(extra="forbid")

    ru: str = Field(..., max_length=1000)
    kk: str = Field(..., max_length=1000)
    en: str = Field(..., max_length=1000)

    _storable_texts = field_validator("ru", "kk", "en")(_storable)


class AdminIncidentUserNoticeRequest(BaseModel):
    """BRQ-13 S5 step 3, AC11. `user_ids` is required for `listed_users`
    (`INCIDENT_NOTICE_TEXT_MISSING` when empty) and must be empty for `all_active_users`.
    Duplicate user ids and channels are sent once. SMS goes out only when `channels` holds
    `sms`."""

    model_config = ConfigDict(extra="forbid")

    audience: NoticeAudience
    user_ids: list[UUID] = Field(
        ...,
        max_length=100000,
        description="Required for listed_users; empty otherwise.",
    )
    channels: list[NoticeChannel] = Field(..., min_length=1)
    texts: AdminIncidentNoticeTexts

    @model_validator(mode="after")
    def _no_users_for_all_active_users(self) -> AdminIncidentUserNoticeRequest:
        if self.audience == "all_active_users" and self.user_ids:
            raise ValueError("user_ids must be empty for all_active_users")
        return self

    def to_command(self) -> NotifyUsersCommand:
        return NotifyUsersCommand(
            audience=DomainNoticeAudience(self.audience),
            user_ids=tuple(dict.fromkeys(self.user_ids)),
            channels=tuple(
                DomainNoticeChannel(channel) for channel in dict.fromkeys(self.channels)
            ),
            texts=NoticeTexts(ru=self.texts.ru, kk=self.texts.kk, en=self.texts.en),
        )


class AdminIncidentCloseRequest(BaseModel):
    """S5 step 4. `not_breach_justification` is required (not blank) when the incident is
    assessed `not_personal_data_breach` (`INCIDENT_STEPS_INCOMPLETE`); for a breach it is not
    stored."""

    model_config = ConfigDict(extra="forbid")

    root_cause: str = Field(..., min_length=5, max_length=4000)
    fix: str = Field(..., min_length=5, max_length=4000)
    not_breach_justification: str | None = Field(
        ...,
        max_length=4000,
        description="Required when classification is not_personal_data_breach (A14).",
    )

    _storable_texts = field_validator("root_cause", "fix", "not_breach_justification")(_storable)

    @field_validator("root_cause", "fix")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        """Only spaces still pass `minLength: 5`; refuse them as a validation error (422)."""
        if not value.strip():
            raise ValueError("text must not be blank")
        return value

    def to_command(self) -> CloseIncidentCommand:
        return CloseIncidentCommand(
            root_cause=self.root_cause,
            fix=self.fix,
            not_breach_justification=self.not_breach_justification,
        )
