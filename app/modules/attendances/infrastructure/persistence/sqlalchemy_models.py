from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    ARRAY,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.common.clock import utc_now
from app.core.database import Base

_METHODS = "'qr', 'checkoff', 'moderator', 'author'"


def _timestamp(*, nullable: bool = False) -> Mapped[datetime]:
    if nullable:
        return mapped_column(DateTime(timezone=True), nullable=True)
    return mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


class AttendanceEventStateModel(Base):
    """One row per published event: times, recording status and the job markers (§2)."""

    __tablename__ = "attendance_event_states"
    __table_args__ = (
        CheckConstraint(
            "recording_status IN ('pending', 'recorded', 'not_recorded')", name="recording_status"
        ),
        Index("ix_attendance_event_states_status_end", "recording_status", "end_at"),
        Index("ix_attendance_event_states_organizer_status", "organizer_id", "recording_status"),
        Index(
            "ix_attendance_event_states_author_due",
            "start_at",
            postgresql_where=text("author_record_created_at IS NULL AND cancelled_at IS NULL"),
        ),
        Index(
            "ix_attendance_event_states_evaluation_due",
            "end_at",
            postgresql_where=text("evaluated_at IS NULL AND cancelled_at IS NULL"),
        ),
    )

    event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    organizer_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    qr_key_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    recording_status: Mapped[str] = mapped_column(
        String(12), nullable=False, default="pending", server_default="pending"
    )
    confirmations_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    author_record_created_at: Mapped[datetime | None] = _timestamp(nullable=True)
    evaluated_at: Mapped[datetime | None] = _timestamp(nullable=True)
    cancelled_at: Mapped[datetime | None] = _timestamp(nullable=True)
    updated_at: Mapped[datetime] = _timestamp()


class AttendanceRecordModel(Base):
    """One active record per person per event; the methods are a set. No location (4.9)."""

    __tablename__ = "attendance_records"
    __table_args__ = (
        CheckConstraint("cardinality(methods) >= 1", name="methods_not_empty"),
        CheckConstraint(f"methods <@ ARRAY[{_METHODS}]::varchar[]", name="methods_known"),
        CheckConstraint("NOT ('author' = ANY(methods)) OR is_author", name="author_method"),
        Index(
            "uq_attendance_records_event_user_active",
            "event_id",
            "user_id",
            unique=True,
            postgresql_where=text("removed_at IS NULL"),
        ),
        Index(
            "ix_attendance_records_user_active",
            "user_id",
            postgresql_where=text("removed_at IS NULL"),
        ),
        Index(
            "ix_attendance_records_event_author_active",
            "event_id",
            "is_author",
            postgresql_where=text("removed_at IS NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    is_author: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    methods: Mapped[list[str]] = mapped_column(ARRAY(String(10)), nullable=False)
    created_at: Mapped[datetime] = _timestamp()
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    removed_at: Mapped[datetime | None] = _timestamp(nullable=True)
    updated_at: Mapped[datetime] = _timestamp()


class AttendanceCorrectionLogModel(Base):
    """Immutable log of every add and removal; there is no update or delete path (BRQ-13 R13)."""

    __tablename__ = "attendance_correction_logs"
    __table_args__ = (
        CheckConstraint(
            "actor_kind IN ('participant', 'organizer', 'moderator', 'system')", name="actor_kind"
        ),
        CheckConstraint("action IN ('add', 'remove')", name="action"),
        CheckConstraint(f"method IN ({_METHODS})", name="method"),
        CheckConstraint(
            "reason IS NULL OR char_length(reason) BETWEEN 5 AND 500", name="reason_length"
        ),
        CheckConstraint("actor_kind <> 'moderator' OR reason IS NOT NULL", name="moderator_reason"),
        Index("ix_attendance_correction_logs_event", "event_id", "created_at"),
        Index("ix_attendance_correction_logs_record", "record_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    record_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("attendance_records.id"), nullable=False
    )
    event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    actor_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    actor_kind: Mapped[str] = mapped_column(String(12), nullable=False)
    action: Mapped[str] = mapped_column(String(6), nullable=False)
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    case_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = _timestamp()
