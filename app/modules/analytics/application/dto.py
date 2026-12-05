from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from app.common.contracts.catalogs import CatalogItemValue
from app.modules.analytics.domain.entities import EventMetric, WeeklyMetric
from app.modules.analytics.domain.enums import EventType, MetricRecordingStatus


@dataclass(frozen=True)
class MetricsListRequest:
    """Paging and order of a Metrics screen list, as the client sent them."""

    page_number: int
    limit: int
    sort_key: str
    descending: bool


@dataclass(frozen=True)
class EventMetricsQuery:
    """The filters of `admin_analytics_list_event_metrics` (and of the `events` export)."""

    first_day: date
    last_day: date
    event_type: EventType | None = None
    category_id: UUID | None = None
    recording_status: MetricRecordingStatus | None = None


@dataclass(frozen=True)
class EventMetricItem:
    """One per-event row with its category named in the request language."""

    metric: EventMetric
    category: CatalogItemValue


@dataclass(frozen=True)
class WeeklyMetricPageDto:
    items: tuple[WeeklyMetric, ...]
    last_recalculated_at: datetime | None
    page_number: int
    limit: int
    total_items: int


@dataclass(frozen=True)
class EventMetricPageDto:
    items: tuple[EventMetricItem, ...]
    last_recalculated_at: datetime | None
    page_number: int
    limit: int
    total_items: int


@dataclass(frozen=True)
class KzCountsRun:
    """Outcome of one `analytics.count_kz_users` run: numbers only."""

    days_counted: int
    days_failed: int
    month_written: str | None
    alerted: bool
