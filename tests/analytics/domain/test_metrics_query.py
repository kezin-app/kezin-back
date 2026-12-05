from datetime import UTC, date, datetime, timedelta

import pytest

from app.modules.analytics.domain.entities import MetricsPeriod
from app.modules.analytics.domain.exceptions import AnalyticsRangeInvalidError
from app.modules.analytics.domain.rules.metrics_query import metrics_period, period_instants

FIRST = date(2026, 1, 1)


@pytest.mark.parametrize("days", [0, 1, 399, 400])
def test_a_period_of_up_to_400_days_after_from_is_accepted(days: int) -> None:
    last = FIRST + timedelta(days=days)

    assert metrics_period(FIRST, last) == MetricsPeriod(first_day=FIRST, last_day=last)


@pytest.mark.parametrize("last", [FIRST + timedelta(days=401), FIRST - timedelta(days=1)])
def test_a_period_ending_before_it_starts_or_longer_than_400_days_is_refused(last: date) -> None:
    with pytest.raises(AnalyticsRangeInvalidError) as raised:
        metrics_period(FIRST, last)

    assert raised.value.code == "ANALYTICS_RANGE_INVALID"


def test_the_period_covers_whole_almaty_days_in_utc() -> None:
    start, end = period_instants(MetricsPeriod(date(2026, 12, 1), date(2026, 12, 7)))

    assert start == datetime(2026, 11, 30, 19, 0, tzinfo=UTC)
    assert end == datetime(2026, 12, 7, 19, 0, tzinfo=UTC)
