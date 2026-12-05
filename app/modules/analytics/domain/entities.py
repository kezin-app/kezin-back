from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from app.modules.analytics.domain.enums import EventType, MetricRecordingStatus


@dataclass(frozen=True)
class EventMetric:
    """One row of `analytics_event_metrics` (analytics.md §2.2): the event id and numbers only."""

    event_id: UUID
    type: EventType
    category_id: UUID
    start_at: datetime
    week_start: date
    recording_status: MetricRecordingStatus
    participant_records: int
    author_record: bool
    confirmations: int | None
    attendance_rate_percent: int | None
    participants_at_start: int | None
    capacity: int
    fill_rate_percent: int | None
    updated_at: datetime


@dataclass(frozen=True)
class WeekEventCounts:
    """The counts of one event that Weekly Attended Participations sums (BRQ-06 R7)."""

    recording_status: MetricRecordingStatus
    participant_records: int
    author_record: bool


@dataclass(frozen=True)
class KzDailyCount:
    """One row of `analytics_kz_daily_counts`: a day and numbers, no identifier."""

    day: date
    count: int
    guest_estimate: int | None
    method_version: str


@dataclass(frozen=True)
class StoredKzDailyCount:
    """A stored row of `analytics_kz_daily_counts` with the time it was computed."""

    day: date
    count: int
    guest_estimate: int | None
    method_version: str
    computed_at: datetime
