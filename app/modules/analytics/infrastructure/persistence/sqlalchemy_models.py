from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.common.clock import utc_now
from app.core.database import Base
from app.modules.analytics.domain.enums import AlertKind, CounterName, CounterPlatform, EventType

_NIL_UUID = "00000000-0000-0000-0000-000000000000"


def _in(values: type) -> str:
    return ", ".join(f"'{item.value}'" for item in values)  # type: ignore[attr-defined]


class DailyCounterModel(Base):
    """A per-day counter with its dimensions and nothing else (analytics.md §2.1).

    No user, device, install, address or hour is stored. The unique expression index makes the
    nullable dimensions part of the key, so ingest is one `ON CONFLICT DO UPDATE` per key.
    """

    __tablename__ = "analytics_daily_counters"
    __table_args__ = (
        CheckConstraint(f"name IN ({_in(CounterName)})", name="name"),
        CheckConstraint(f"platform IN ({_in(CounterPlatform)})", name="platform"),
        CheckConstraint(f"event_type IN ({_in(EventType)})", name="event_type"),
        CheckConstraint("count >= 0", name="count"),
        Index(
            "uq_analytics_daily_counters_dims",
            "day",
            "name",
            text("coalesce(platform, '')"),
            text("coalesce(app_version, '')"),
            text("coalesce(screen, '')"),
            text(f"coalesce(category_id, '{_NIL_UUID}'::uuid)"),
            text("coalesce(event_type, '')"),
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    name: Mapped[str] = mapped_column(String(16), nullable=False)
    platform: Mapped[str | None] = mapped_column(String(8), nullable=True)
    app_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    screen: Mapped[str | None] = mapped_column(String(40), nullable=True)
    category_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    event_type: Mapped[str | None] = mapped_column(String(8), nullable=True)
    count: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


class EventMetricModel(Base):
    """Counts of one evaluated, non-cancelled event (analytics.md §2.2); event id and numbers only."""

    __tablename__ = "analytics_event_metrics"
    __table_args__ = (
        CheckConstraint(f"type IN ({_in(EventType)})", name="type"),
        CheckConstraint(
            "recording_status IN ('pending', 'recorded', 'not_recorded')", name="recording_status"
        ),
        Index("ix_analytics_event_metrics_start_at", "start_at"),
        Index("ix_analytics_event_metrics_week_status", "week_start", "recording_status"),
    )

    event_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    type: Mapped[str] = mapped_column(String(8), nullable=False)
    category_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    week_start: Mapped[date] = mapped_column(Date, nullable=False)
    recording_status: Mapped[str] = mapped_column(
        String(12), nullable=False, default="pending", server_default="pending"
    )
    participant_records: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    author_record: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    confirmations: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attendance_rate_percent: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    participants_at_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    fill_rate_percent: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


class WeeklyMetricModel(Base):
    """Weekly Attended Participations of one Monday-based week (analytics.md §2.3)."""

    __tablename__ = "analytics_weekly_metrics"

    week_start: Mapped[date] = mapped_column(Date, primary_key=True)
    weekly_attended_participations: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


class MetricsStateModel(Base):
    """The single row that holds when the metrics were last reconciled (analytics.md §2.4)."""

    __tablename__ = "analytics_metrics_state"
    __table_args__ = (CheckConstraint("id = 1", name="single_row"),)

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False, default=1)
    last_recalculated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class KzDailyCountModel(Base):
    """Users from Kazakhstan active on one day, as a number (analytics.md §2.5)."""

    __tablename__ = "analytics_kz_daily_counts"
    __table_args__ = (CheckConstraint("count >= 0", name="count"),)

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False)
    guest_estimate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    method_version: Mapped[str] = mapped_column(String(20), nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KzMonthlyCountModel(Base):
    """Unique users from Kazakhstan active in one month (analytics.md §2.6)."""

    __tablename__ = "analytics_kz_monthly_counts"

    month: Mapped[str] = mapped_column(String(7), primary_key=True)
    unique_users: Mapped[int] = mapped_column(Integer, nullable=False)
    average_daily: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    method_version: Mapped[str] = mapped_column(String(20), nullable=False)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ThresholdAlertModel(Base):
    """One early warning about the users threshold; at most one per 30 days (analytics.md §2.7)."""

    __tablename__ = "analytics_threshold_alerts"
    __table_args__ = (CheckConstraint(f"kind IN ({_in(AlertKind)})", name="kind"),)

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    measured_value: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    alerted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
