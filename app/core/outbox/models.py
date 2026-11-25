from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class OutboxEventModel(Base):
    """A domain event or a job request (`name = job:<module>.<job>`) awaiting dispatch."""

    __tablename__ = "outbox_events"
    __table_args__ = (
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("aggregate_seq >= 1", name="aggregate_seq_positive"),
        UniqueConstraint("aggregate_type", "aggregate_id", "aggregate_seq"),
        Index(
            "ix_outbox_events_undispatched",
            "occurred_at",
            "aggregate_seq",
            postgresql_where=text("dispatched_at IS NULL"),
        ),
    )

    outbox_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    aggregate_type: Mapped[str] = mapped_column(Text, nullable=False)
    aggregate_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    aggregate_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    schedule_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    queueing_lock: Mapped[str | None] = mapped_column(Text, nullable=True)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EventInboxModel(Base):
    """One row per (subscriber, event) whose effect is committed."""

    __tablename__ = "event_inbox"

    subscriber: Mapped[str] = mapped_column(Text, primary_key=True)
    outbox_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)


class OutboxDeadLetterModel(Base):
    """A delivery that stopped retrying, or an outbox row nothing could be dispatched for."""

    __tablename__ = "outbox_dead_letters"

    subscriber: Mapped[str] = mapped_column(Text, primary_key=True)
    outbox_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    last_error: Mapped[str] = mapped_column(Text, nullable=False)
    dead_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
