"""The incidents tables (`incidents.md` §2; BRQ-13 S5, R6, 4.7). Every staff and user id is a
plain reference with no foreign key; the only foreign keys stay inside the module.

Immutability is enforced in the database by the triggers of migration `0039_incidents_schema`
(SPEC DEC-I8): the business columns of `incidents` never change, `status` and
`classification` only move forward, the other lifecycle columns are set once, and nothing is
deleted. `incident_steps` is append-only; `incident_user_notices` is append-only except the
erasure of `user_ids` (D-27).
"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    ARRAY,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.common.clock import utc_now
from app.core.database import Base

STATUSES = "'open', 'contained', 'authority_notified', 'users_notified', 'remediated', 'closed'"
CLASSIFICATIONS = "'undetermined', 'personal_data_breach', 'not_personal_data_breach'"
STEP_KINDS = (
    "'contain', 'assess', 'notify_authority', 'notify_users', 'remediate', 'document', 'note'"
)
AUDIENCES = "'listed_users', 'all_active_users'"
CHANNELS = "'in_app', 'push', 'sms'"


def _timestamp(*, nullable: bool = False) -> Mapped[datetime]:
    if nullable:
        return mapped_column(DateTime(timezone=True), nullable=True)
    return mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


class IncidentModel(Base):
    """A registered security incident (`incidents.md` §2.1). Business columns are written once at
    registration; the lifecycle columns are set by the step, notice and close use cases and by
    the deadline job."""

    __tablename__ = "incidents"
    __table_args__ = (
        CheckConstraint(
            "incident_number ~ '^INC-[0-9]{4}-[0-9]{3}$'", name="incident_number_format"
        ),
        CheckConstraint("char_length(description) BETWEEN 10 AND 4000", name="description_length"),
        CheckConstraint("cardinality(systems) >= 1", name="systems_not_empty"),
        CheckConstraint(
            "subjects_count_estimate IS NULL OR subjects_count_estimate >= 0",
            name="subjects_count_estimate",
        ),
        CheckConstraint("discovered_at <= registered_at", name="discovered_before_registered"),
        CheckConstraint("authority_due_at > discovered_at", name="authority_due_after_discovery"),
        CheckConstraint(f"status IN ({STATUSES})", name="status"),
        CheckConstraint(f"classification IN ({CLASSIFICATIONS})", name="classification"),
        CheckConstraint(
            "status <> 'closed' OR (closed_at IS NOT NULL AND closed_by IS NOT NULL)",
            name="closed_has_closer",
        ),
        Index("ix_incidents_status_authority_due", "status", "authority_due_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    incident_number: Mapped[str] = mapped_column(String(12), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    registered_at: Mapped[datetime] = _timestamp()
    registered_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    responsible_person: Mapped[str] = mapped_column(String(200), nullable=False)
    systems: Mapped[list[str]] = mapped_column(ARRAY(String(100)), nullable=False)
    data_categories: Mapped[list[str]] = mapped_column(
        ARRAY(String(100)), nullable=False, default=list, server_default=text("'{}'")
    )
    subjects_count_estimate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    consequences: Mapped[str | None] = mapped_column(Text, nullable=True)
    authority_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="open", server_default="open"
    )
    classification: Mapped[str] = mapped_column(
        String(28), nullable=False, default="undetermined", server_default="undetermined"
    )
    alerted_75_at: Mapped[datetime | None] = _timestamp(nullable=True)
    overdue_alerted_at: Mapped[datetime | None] = _timestamp(nullable=True)
    authority_notified_at: Mapped[datetime | None] = _timestamp(nullable=True)
    users_notified_at: Mapped[datetime | None] = _timestamp(nullable=True)
    root_cause: Mapped[str | None] = mapped_column(Text, nullable=True)
    fix: Mapped[str | None] = mapped_column(Text, nullable=True)
    not_breach_justification: Mapped[str | None] = mapped_column(Text, nullable=True)
    closed_at: Mapped[datetime | None] = _timestamp(nullable=True)
    closed_by: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)


class IncidentStepModel(Base):
    """One checklist entry (`incidents.md` §2.2). Append-only: a correction is a new `note`."""

    __tablename__ = "incident_steps"
    __table_args__ = (
        CheckConstraint(f"kind IN ({STEP_KINDS})", name="kind"),
        CheckConstraint(
            f"classification IS NULL OR classification IN ({CLASSIFICATIONS})",
            name="classification",
        ),
        CheckConstraint(
            "kind <> 'assess' OR classification IS NOT NULL", name="assess_has_classification"
        ),
        CheckConstraint("char_length(note) <= 4000", name="note_length"),
        CheckConstraint("done_at <= recorded_at", name="done_before_recorded"),
        Index("ix_incident_steps_incident_recorded", "incident_id", "recorded_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    incident_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("incidents.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    done_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_ref: Mapped[str | None] = mapped_column(String(500), nullable=True)
    classification: Mapped[str | None] = mapped_column(String(28), nullable=True)
    recorded_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    recorded_at: Mapped[datetime] = _timestamp()


class IncidentUserNoticeModel(Base):
    """A user notice sent for an incident (`incidents.md` §2.3). Append-only; `user_ids` is emptied
    12 months after the incident closes and `recipients_count` stays (D-27)."""

    __tablename__ = "incident_user_notices"
    __table_args__ = (
        CheckConstraint(f"audience IN ({AUDIENCES})", name="audience"),
        CheckConstraint("cardinality(channels) >= 1", name="channels_not_empty"),
        CheckConstraint(f"channels <@ ARRAY[{CHANNELS}]::varchar[]", name="channels_known"),
        CheckConstraint("recipients_count >= 0", name="recipients_count"),
        CheckConstraint(
            "jsonb_typeof(texts) = 'object' AND texts ?& ARRAY['ru', 'kk', 'en']",
            name="texts_locales",
        ),
        Index("ix_incident_user_notices_incident", "incident_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    incident_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("incidents.id"), nullable=False
    )
    audience: Mapped[str] = mapped_column(String(16), nullable=False)
    user_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid(as_uuid=True)), nullable=False, default=list, server_default=text("'{}'")
    )
    recipients_count: Mapped[int] = mapped_column(Integer, nullable=False)
    channels: Mapped[list[str]] = mapped_column(ARRAY(String(8)), nullable=False)
    texts: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sent_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)


class IncidentCounterModel(Base):
    """The last incident number given in a year (Asia/Almaty), locked by the registration use
    case so numbers have no gaps (`incidents.md` §2.4)."""

    __tablename__ = "incident_counter"
    __table_args__ = (CheckConstraint("last_value BETWEEN 0 AND 999", name="last_value"),)

    year: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    last_value: Mapped[int] = mapped_column(Integer, nullable=False)
