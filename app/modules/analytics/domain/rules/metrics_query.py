"""The period and sort rules shared by the Metrics screen lists, their CSV export and the
counters list (analytics.admin.yaml; analytics.md §8; BRQ-13 S8 steps 2-5; BRQ-14 S4 step 3)."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Final

from app.modules.analytics.domain.entities import MetricsPeriod
from app.modules.analytics.domain.exceptions import AnalyticsRangeInvalidError
from app.modules.analytics.domain.rules.metric_week import METRICS_TIMEZONE

MAX_PERIOD_DAYS: Final = 400
WEEKLY_SORT_KEYS: Final = ("week_start",)
EVENT_SORT_KEYS: Final = ("start_at", "attendance_rate_percent", "fill_rate_percent")
COUNTER_SORT_KEYS: Final = ("day", "count")


def metrics_period(first_day: date, last_day: date) -> MetricsPeriod:
    """The period from `from` to `to`, both inclusive. `to` before `from` or more than 400 days
    after it is `ANALYTICS_RANGE_INVALID`."""
    if last_day < first_day or (last_day - first_day).days > MAX_PERIOD_DAYS:
        raise AnalyticsRangeInvalidError(first_day, last_day)
    return MetricsPeriod(first_day=first_day, last_day=last_day)


def period_instants(period: MetricsPeriod) -> tuple[datetime, datetime]:
    """The UTC instants `[start, end)` of the period's Asia/Almaty days: midnight of the first day
    and midnight after the last day."""
    start = datetime.combine(period.first_day, time.min, tzinfo=METRICS_TIMEZONE)
    end = datetime.combine(period.last_day + timedelta(days=1), time.min, tzinfo=METRICS_TIMEZONE)
    return start.astimezone(UTC), end.astimezone(UTC)
