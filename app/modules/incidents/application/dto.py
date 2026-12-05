from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.common.pagination.schemas import PaginationMeta, PaginationParams
from app.modules.incidents.domain.entities import NoticeTexts
from app.modules.incidents.domain.enums import (
    IncidentClassification,
    IncidentStatus,
    IncidentStepKind,
    NoticeAudience,
    NoticeChannel,
)
from app.modules.incidents.domain.rules.checklist import ChecklistItem


@dataclass(frozen=True)
class CreateIncidentCommand:
    title: str
    description: str
    discovered_at: datetime
    responsible_person: str
    systems: tuple[str, ...]
    data_categories: tuple[str, ...]
    subjects_count_estimate: int | None
    consequences: str | None


@dataclass(frozen=True)
class RecordStepCommand:
    """`AdminIncidentStepCreateRequest`."""

    kind: IncidentStepKind
    done_at: datetime
    note: str | None
    evidence_ref: str | None
    classification: IncidentClassification | None


@dataclass(frozen=True)
class NotifyUsersCommand:
    """`AdminIncidentUserNoticeRequest`. `user_ids` and `channels` have no duplicates;
    `user_ids` is empty for `all_active_users`."""

    audience: NoticeAudience
    user_ids: tuple[UUID, ...]
    channels: tuple[NoticeChannel, ...]
    texts: NoticeTexts


@dataclass(frozen=True)
class ListIncidentsQuery:
    request: PaginationParams
    status: IncidentStatus | None


@dataclass(frozen=True)
class StaffRefDto:
    """`AdminIncidentStaffRef`. `is_deleted` is true for a deleted account or one the users
    module no longer knows; the API boundary then shows the localized "Deleted user"."""

    user_id: UUID
    display_name: str
    is_deleted: bool


@dataclass(frozen=True)
class IncidentStepDto:
    step_id: UUID
    kind: IncidentStepKind
    done_at: datetime
    note: str | None
    evidence_ref: str | None
    classification: IncidentClassification | None
    recorded_by: StaffRefDto
    recorded_at: datetime


@dataclass(frozen=True)
class IncidentUserNoticeDto:
    notice_id: UUID
    audience: NoticeAudience
    recipients_count: int
    channels: tuple[NoticeChannel, ...]
    sent_at: datetime
    sent_by: StaffRefDto


@dataclass(frozen=True)
class IncidentDto:
    """`AdminIncidentResponse`: the incident with its checklist, step log and notices."""

    incident_id: UUID
    incident_number: str
    status: IncidentStatus
    classification: IncidentClassification
    title: str
    description: str
    discovered_at: datetime
    registered_at: datetime
    registered_by: StaffRefDto
    responsible_person: str
    systems: tuple[str, ...]
    data_categories: tuple[str, ...]
    subjects_count_estimate: int | None
    consequences: str | None
    authority_due_at: datetime
    alerted_75_at: datetime | None
    is_authority_overdue: bool
    authority_notified_at: datetime | None
    users_notified_at: datetime | None
    root_cause: str | None
    fix: str | None
    not_breach_justification: str | None
    closed_at: datetime | None
    closed_by: StaffRefDto | None
    checklist: tuple[ChecklistItem, ...]
    steps: tuple[IncidentStepDto, ...]
    user_notices: tuple[IncidentUserNoticeDto, ...]


@dataclass(frozen=True)
class IncidentSummaryDto:
    incident_id: UUID
    incident_number: str
    status: IncidentStatus
    classification: IncidentClassification
    discovered_at: datetime
    authority_due_at: datetime
    is_authority_overdue: bool
    title: str
    closed_at: datetime | None


@dataclass(frozen=True)
class IncidentPageDto:
    items: tuple[IncidentSummaryDto, ...]
    pagination: PaginationMeta


@dataclass(frozen=True)
class IncidentOperator:
    """Operator named in the authority notice, from settings `INCIDENT_OPERATOR_NAME` and
    `INCIDENT_OPERATOR_CONTACT` (doc 10 §16; BRQ-14 R5)."""

    name: str
    contact: str


@dataclass(frozen=True)
class AuthorityNoticeDto:
    """`AdminIncidentAuthorityNoticeResponse`."""

    incident_id: UUID
    operator_name: str
    operator_contact: str
    text_ru: str
    text_kk: str
    generated_at: datetime


@dataclass(frozen=True)
class CloseIncidentCommand:
    """`AdminIncidentCloseRequest`."""

    root_cause: str
    fix: str
    not_breach_justification: str | None
