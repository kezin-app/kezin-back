from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from app.common.contracts.catalogs import CatalogItemValue
from app.modules.analytics.domain.entities import (
    DailyCounter,
    EventMetric,
    StoredKzDailyCount,
    WeeklyMetric,
)
from app.modules.analytics.domain.enums import CounterName, EventType, MetricRecordingStatus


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


@dataclass(frozen=True)
class KzGuestEstimate:
    """The labelled guest estimate of the last month (BRQ-13 R9; Q-ANALYTICS-4): a number only."""

    average_daily_last_month: Decimal | None
    views_per_session: int


@dataclass(frozen=True)
class KzUserCountSummary:
    """`admin_analytics_get_kz_user_count_summary`: counts and averages, no identifier."""

    last_month: str
    average_daily_last_month: Decimal | None
    average_monthly_last_6_months: Decimal | None
    months_included: int
    latest_day: date | None
    latest_count: int | None
    rolling_30_day_average: Decimal | None
    alert_threshold: int
    threshold_exceeded: bool
    guest_estimate: KzGuestEstimate | None
    method_version: str


@dataclass(frozen=True)
class KzDailyCountPage:
    items: Sequence[StoredKzDailyCount]
    page_number: int
    limit: int
    total_items: int


@dataclass(frozen=True)
class FunnelQuery:
    """The parameters of `admin_analytics_get_funnel`."""

    first_day: date
    last_day: date
    platform: str | None = None
    category_id: UUID | None = None
    event_type: EventType | None = None


@dataclass(frozen=True)
class CounterQuery:
    """The filters of `admin_analytics_list_counters`."""

    first_day: date
    last_day: date
    name: CounterName | None = None
    platform: str | None = None


@dataclass(frozen=True)
class CounterPageDto:
    items: tuple[DailyCounter, ...]
    page_number: int
    limit: int
    total_items: int
