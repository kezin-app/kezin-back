from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.common.clock import utc_now
from app.core.database import Base


def _timestamp(*, nullable: bool = False) -> Mapped[datetime]:
    if nullable:
        return mapped_column(DateTime(timezone=True), nullable=True)
    return mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


def _uuid_column(*, nullable: bool = False) -> Mapped[UUID]:
    return mapped_column(Uuid(as_uuid=True), nullable=nullable)


class ParticipationModel(Base):
    """One attempt by a user on an event; a pending request is a row in status `pending`
    (`participations.md` §2)."""

    __tablename__ = "participations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('going', 'pending', 'declined', 'expired', 'cancelled', 'left')",
            name="status",
        ),
        CheckConstraint(
            "join_path IN ('open', 'approval', 'scanner', 'waitlist_promotion', "
            "'organizer_promotion')",
            name="join_path",
        ),
        CheckConstraint("decision IN ('approved', 'declined')", name="decision"),
        CheckConstraint(
            "expiry_reason IN ('event_started', 'event_cancelled')", name="expiry_reason"
        ),
        CheckConstraint(
            "end_reason IN ('self', 'released', 'removed_by_moderation', 'blocked', "
            "'account_closed')",
            name="end_reason",
        ),
        CheckConstraint("status <> 'declined' OR decision IS NOT NULL", name="declined_decision"),
        CheckConstraint("status <> 'expired' OR expiry_reason IS NOT NULL", name="expired_reason"),
        Index(
            "uq_participations_event_user_active",
            "event_id",
            "user_id",
            unique=True,
            postgresql_where=text("status IN ('going', 'pending')"),
        ),
        Index("ix_participations_event_status_joined", "event_id", "status", "joined_at"),
        Index("ix_participations_user_status", "user_id", "status"),
        Index(
            "ix_participations_event_pending_requested",
            "event_id",
            "status",
            "requested_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    event_id: Mapped[UUID] = _uuid_column()
    user_id: Mapped[UUID] = _uuid_column()
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    join_path: Mapped[str] = mapped_column(String(20), nullable=False)
    via_reliability_restriction: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    requested_at: Mapped[datetime | None] = _timestamp(nullable=True)
    decision: Mapped[str | None] = mapped_column(String(10), nullable=True)
    decided_by: Mapped[UUID | None] = _uuid_column(nullable=True)
    decided_at: Mapped[datetime | None] = _timestamp(nullable=True)
    expiry_reason: Mapped[str | None] = mapped_column(String(15), nullable=True)
    joined_at: Mapped[datetime | None] = _timestamp(nullable=True)
    left_at: Mapped[datetime | None] = _timestamp(nullable=True)
    end_reason: Mapped[str | None] = mapped_column(String(25), nullable=True)
    late_withdrawal: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = _timestamp()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=func.now(),
    )


class ParticipationEventCounterModel(Base):
    """The lock row of seat allocation: every seat change locks it (`participations.md` §2)."""

    __tablename__ = "participation_event_counters"
    __table_args__ = (
        CheckConstraint("capacity >= 2", name="capacity"),
        CheckConstraint("going_count >= 0", name="going_count_not_negative"),
        CheckConstraint("going_count <= capacity - 1", name="going_count"),
    )

    event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    organizer_id: Mapped[UUID] = _uuid_column()
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    going_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    going_count_at_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_material_change_at: Mapped[datetime | None] = _timestamp(nullable=True)
    joinable: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    start_processed_at: Mapped[datetime | None] = _timestamp(nullable=True)
    cancelled_at: Mapped[datetime | None] = _timestamp(nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=func.now(),
    )


class WaitlistEntryModel(Base):
    __tablename__ = "waitlist_entries"
    __table_args__ = (
        CheckConstraint("status IN ('waiting', 'promoted', 'left', 'closed')", name="status"),
        CheckConstraint(
            "close_reason IN ('event_started', 'event_cancelled')", name="close_reason"
        ),
        Index(
            "uq_waitlist_entries_event_user_waiting",
            "event_id",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'waiting'"),
        ),
        Index(
            "ix_waitlist_entries_event_queue",
            "event_id",
            "status",
            text("is_priority DESC"),
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    event_id: Mapped[UUID] = _uuid_column()
    user_id: Mapped[UUID] = _uuid_column()
    participation_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("participations.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(10), nullable=False, default="waiting", server_default="waiting"
    )
    is_priority: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = _timestamp()
    ended_at: Mapped[datetime | None] = _timestamp(nullable=True)
    close_reason: Mapped[str | None] = mapped_column(String(15), nullable=True)


class AttendanceConfirmationModel(Base):
    __tablename__ = "attendance_confirmations"
    __table_args__ = (
        CheckConstraint("status IN ('confirmed', 'reset')", name="status"),
        CheckConstraint("source IN ('user', 'scanner')", name="source"),
        UniqueConstraint("participation_id"),
        Index("ix_attendance_confirmations_event_status", "event_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    participation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("participations.id"), nullable=False
    )
    event_id: Mapped[UUID] = _uuid_column()
    user_id: Mapped[UUID] = _uuid_column()
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    source: Mapped[str] = mapped_column(String(10), nullable=False)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reset_at: Mapped[datetime | None] = _timestamp(nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=func.now(),
    )


class RestrictionOverrideLogModel(Base):
    """Immutable log of an Organizer overriding the reliability restriction (BRQ-05 R5)."""

    __tablename__ = "restriction_override_logs"
    __table_args__ = (
        CheckConstraint(
            "action IN ('approved_restricted_request', 'promoted_out_of_order')", name="action"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    organizer_id: Mapped[UUID] = _uuid_column()
    user_id: Mapped[UUID] = _uuid_column()
    event_id: Mapped[UUID] = _uuid_column()
    participation_id: Mapped[UUID] = _uuid_column()
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    created_at: Mapped[datetime] = _timestamp()


class ReliabilitySampleModel(Base):
    """Projection fed by attendances: one row per confirmed participation of an evaluated
    event."""

    __tablename__ = "reliability_samples"
    __table_args__ = (
        Index(
            "ix_reliability_samples_user_counted_start",
            "user_id",
            "counted",
            text("event_start_at DESC"),
        ),
    )

    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    event_start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attended: Mapped[bool] = mapped_column(Boolean, nullable=False)
    counted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=func.now(),
    )


class ReliabilityRestrictionModel(Base):
    """Projection of reports events (AD-17): this module never starts or ends a restriction."""

    __tablename__ = "reliability_restrictions"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'lifted')", name="status"),
        CheckConstraint("source IN ('automated', 'moderator')", name="source"),
        CheckConstraint(
            "lift_reason IN ('appeal_upheld', 'moderator_lifted', 'metric_recovered', 'expired')",
            name="lift_reason",
        ),
        CheckConstraint(
            "metric_percent IS NULL OR (metric_percent >= 0 AND metric_percent <= 100)",
            name="metric_percent",
        ),
        UniqueConstraint("decision_id"),
        Index("ix_reliability_restrictions_user_status", "user_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = _uuid_column()
    status: Mapped[str] = mapped_column(
        String(10), nullable=False, default="active", server_default="active"
    )
    source: Mapped[str] = mapped_column(String(10), nullable=False)
    decision_id: Mapped[UUID] = _uuid_column()
    reason_code: Mapped[str] = mapped_column(String(100), nullable=False)
    metric_percent: Mapped[int | None] = mapped_column(Integer, nullable=True)
    confirmations_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime | None] = _timestamp(nullable=True)
    lifted_at: Mapped[datetime | None] = _timestamp(nullable=True)
    lift_reason: Mapped[str | None] = mapped_column(String(20), nullable=True)
    case_id: Mapped[UUID | None] = _uuid_column(nullable=True)
