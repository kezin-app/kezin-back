from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from app.modules.analytics.domain.enums import CounterName, EventType, MetricRecordingStatus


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


@dataclass(frozen=True, slots=True)
class DailyCounterKey:
    """The dimensions of one `analytics_daily_counters` row (analytics.md §2.1). Nothing in it
    identifies a person: a day, a counter name and the event's category and type."""

    day: date
    name: CounterName
    platform: str | None = None
    app_version: str | None = None
    screen: str | None = None
    category_id: UUID | None = None
    event_type: str | None = None


@dataclass(frozen=True)
class WeeklyMetric:
    """One row of `analytics_weekly_metrics` (analytics.md §2.3)."""

    week_start: date
    weekly_attended_participations: int
    updated_at: datetime


@dataclass(frozen=True)
class MetricsPeriod:
    """A validated Metrics screen period: Asia/Almaty days, both inclusive (BRQ-13 S8 step 2)."""

    first_day: date
    last_day: date


@dataclass(frozen=True)
class EventMetricFilter:
    """The filters of the per-event metrics list and export (analytics.admin.yaml)."""

    period: MetricsPeriod
    event_type: EventType | None = None
    category_id: UUID | None = None
    recording_status: MetricRecordingStatus | None = None


@dataclass(frozen=True)
class MetricsOrder:
    """A validated sort key and direction of a metrics list."""

    sort_key: str
    descending: bool


@dataclass(frozen=True)
class MetricsWindow:
    """The rows of one page; `limit = None` reads every matching row (the CSV export)."""

    offset: int = 0
    limit: int | None = None


@dataclass(frozen=True)
class KzDailyCount:
    """One row of `analytics_kz_daily_counts`: a day and numbers, no identifier."""

    day: date
    count: int
    guest_estimate: int | None
    method_version: str


@dataclass(frozen=True)
class CounterOccurrence:
    """One item of an ingest batch: occurrences of a name in one UTC hour (BRQ-14 S4 step 2).

    The hour only selects the Asia/Almaty day and is never stored (S4 step 3).
    """

    name: CounterName
    hour: datetime
    screen: str | None
    category_id: UUID | None
    event_type: EventType | None
    count: int


@dataclass(frozen=True)
class CounterIncrement:
    """A summed count of one ingest batch for one counter row."""

    key: DailyCounterKey
    count: int


@dataclass(frozen=True)
class StoredKzDailyCount:
    """A stored row of `analytics_kz_daily_counts` with the time it was computed."""

    day: date
    count: int
    guest_estimate: int | None
    method_version: str
    computed_at: datetime
