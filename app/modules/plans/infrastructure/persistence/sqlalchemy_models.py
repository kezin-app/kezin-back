from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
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


class PlanItemModel(Base):
    """My events read model fed by outbox events (`plans.md` §2; BRQ-08 4.7). The user, event
    and participation ids are plain references with no foreign key."""

    __tablename__ = "plan_items"
    __table_args__ = (
        CheckConstraint("role IN ('participant', 'organizer')", name="role"),
        CheckConstraint(
            "relation IN ('going', 'waitlisted', 'pending', 'organizing')", name="relation"
        ),
        UniqueConstraint("user_id", "event_id", "role", name="uq_plan_items_user_event_role"),
        Index("ix_plan_items_user_end", "user_id", "end_at"),
        Index("ix_plan_items_user_start", "user_id", "start_at"),
        Index("ix_plan_items_event", "event_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    role: Mapped[str] = mapped_column(String(11), nullable=False)
    relation: Mapped[str] = mapped_column(String(10), nullable=False)
    participation_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    cancelled_at: Mapped[datetime | None] = _timestamp(nullable=True)
    source_aggregate_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[datetime] = _timestamp()


class PlanReminderModel(Base):
    """r24 and r2 reminders of going participants (`plans.md` §2, §3; BRQ-08 R3, 4.6). At most
    one scheduled row per user, event and kind; sent and cancelled rows are kept."""

    __tablename__ = "plan_reminders"
    __table_args__ = (
        CheckConstraint("kind IN ('r24', 'r2')", name="kind"),
        CheckConstraint("status IN ('scheduled', 'sent', 'cancelled')", name="status"),
        Index(
            "uq_plan_reminders_user_event_kind_scheduled",
            "user_id",
            "event_id",
            "kind",
            unique=True,
            postgresql_where=text("status = 'scheduled'"),
        ),
        Index("ix_plan_reminders_status_fire", "status", "fire_at"),
        Index("ix_plan_reminders_event", "event_id"),
        Index("ix_plan_reminders_user", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    kind: Mapped[str] = mapped_column(String(3), nullable=False)
    fire_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(9), nullable=False, default="scheduled", server_default="scheduled"
    )
    job_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    rescheduled_at: Mapped[datetime | None] = _timestamp(nullable=True)
    sent_at: Mapped[datetime | None] = _timestamp(nullable=True)
    cancelled_at: Mapped[datetime | None] = _timestamp(nullable=True)
    created_at: Mapped[datetime] = _timestamp()
