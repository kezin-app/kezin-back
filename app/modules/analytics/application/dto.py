from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.modules.analytics.domain.entities import StoredKzDailyCount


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
