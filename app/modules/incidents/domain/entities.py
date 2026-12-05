"""Incident records as the use cases see them (`incidents.md` §2; BRQ-13 4.7 incident).

The text fields may hold personal data of third parties: they never go into a log line, an
error or an event payload.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.modules.incidents.domain.enums import (
    IncidentClassification,
    IncidentStatus,
    IncidentStepKind,
    NoticeAudience,
    NoticeChannel,
)


@dataclass(frozen=True)
class IncidentDraft:
    """The business fields of a new incident (BRQ-13 S5 step 1), written once."""

    title: str
    description: str
    discovered_at: datetime
    responsible_person: str
    systems: tuple[str, ...]
    data_categories: tuple[str, ...]
    subjects_count_estimate: int | None
    consequences: str | None


@dataclass(frozen=True)
class NewIncident:
    """What the registration stores: the draft plus the number, the countdown and the actor."""

    id: UUID
    incident_number: str
    draft: IncidentDraft
    registered_at: datetime
    registered_by: UUID
    authority_due_at: datetime


@dataclass(frozen=True)
class Incident:
    """A stored incident with its lifecycle columns (`incidents.md` §2.1)."""

    id: UUID
    incident_number: str
    title: str
    description: str
    discovered_at: datetime
    registered_at: datetime
    registered_by: UUID
    responsible_person: str
    systems: tuple[str, ...]
    data_categories: tuple[str, ...]
    subjects_count_estimate: int | None
    consequences: str | None
    authority_due_at: datetime
    status: IncidentStatus
    classification: IncidentClassification
    alerted_75_at: datetime | None
    overdue_alerted_at: datetime | None
    authority_notified_at: datetime | None
    users_notified_at: datetime | None
    root_cause: str | None
    fix: str | None
    not_breach_justification: str | None
    closed_at: datetime | None
    closed_by: UUID | None


@dataclass(frozen=True)
class IncidentSummary:
    """One row of the incident list (`AdminIncidentSummary`)."""

    id: UUID
    incident_number: str
    status: IncidentStatus
    classification: IncidentClassification
    discovered_at: datetime
    authority_due_at: datetime
    authority_notified_at: datetime | None
    title: str
    closed_at: datetime | None


@dataclass(frozen=True)
class IncidentStep:
    """One append-only checklist entry (`incidents.md` §2.2)."""

    id: UUID
    incident_id: UUID
    kind: IncidentStepKind
    done_at: datetime
    note: str | None
    evidence_ref: str | None
    classification: IncidentClassification | None
    recorded_by: UUID
    recorded_at: datetime


@dataclass(frozen=True)
class IncidentUserNotice:
    """One user notice as the incident screen shows it (`incidents.md` §2.3); the recipient ids
    and the texts are not read back."""

    id: UUID
    incident_id: UUID
    audience: NoticeAudience
    recipients_count: int
    channels: tuple[NoticeChannel, ...]
    sent_at: datetime
    sent_by: UUID


@dataclass(frozen=True)
class NoticeTexts:
    """The user notice in the three UI languages (BRQ-14 S1.3); each recipient gets the text of
    their own language."""

    ru: str
    kk: str
    en: str


@dataclass(frozen=True)
class NewIncidentUserNotice:
    """What the user notice operation appends (`incidents.md` §2.3): the recipients and the texts
    are stored for the record (BRQ-13 R6) and never logged; `user_ids` is empty for
    `all_active_users` and is erased 12 months after the incident closes (D-27)."""

    id: UUID
    incident_id: UUID
    audience: NoticeAudience
    user_ids: tuple[UUID, ...]
    recipients_count: int
    channels: tuple[NoticeChannel, ...]
    texts: NoticeTexts
    sent_at: datetime
    sent_by: UUID


@dataclass(frozen=True)
class IncidentListFilter:
    """Filter of `admin_incidents_list_incidents`."""

    status: IncidentStatus | None


@dataclass(frozen=True)
class DeadlineCandidate:
    """An incident the deadline job may flag: not closed, authority not notified, not assessed as
    "not a personal-data breach", and a countdown flag still unset (incidents.md §7). Ids, the
    number and times only: no incident text."""

    id: UUID
    incident_number: str
    discovered_at: datetime
    authority_due_at: datetime
    alerted_75_at: datetime | None
    overdue_alerted_at: datetime | None
