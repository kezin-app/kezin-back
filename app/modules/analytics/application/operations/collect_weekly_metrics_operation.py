from datetime import date

from app.common.pagination.exceptions import InvalidSortKeyError
from app.modules.analytics.domain.entities import MetricsOrder, MetricsWindow, WeeklyMetric
from app.modules.analytics.domain.interfaces.repositories import WeeklyMetricRepository
from app.modules.analytics.domain.rules.metrics_query import WEEKLY_SORT_KEYS, metrics_period


async def collect_weekly_metrics(
    weekly_metrics: WeeklyMetricRepository,
    first_day: date,
    last_day: date,
    order: MetricsOrder,
    window: MetricsWindow,
) -> tuple[list[WeeklyMetric], int]:
    """The weeks of the Metrics screen and their number: the screen list reads one page, the CSV
    export (`block=weekly`) every row (BRQ-13 S8 steps 2-5). Raises `ANALYTICS_RANGE_INVALID` and
    `INVALID_SORT_KEY`."""
    period = metrics_period(first_day, last_day)
    if order.sort_key not in WEEKLY_SORT_KEYS:
        raise InvalidSortKeyError(order.sort_key, list(WEEKLY_SORT_KEYS))
    return await weekly_metrics.list_weeks(period, order, window)
