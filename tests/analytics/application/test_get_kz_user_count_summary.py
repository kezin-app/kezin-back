import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from app.modules.analytics.application.dto import KzUserCountSummary
from app.modules.analytics.application.use_cases.get_kz_user_count_summary import (
    GetKzUserCountSummaryUseCase,
)
from tests.analytics.kz_count_fakes import METHOD, InMemoryKzCounts, stored

# 2026-12-04 19:30 UTC is 2026-12-05 00:30 in Almaty: the last complete month is November.
NOW = datetime(2026, 12, 4, 19, 30, tzinfo=UTC)


def _summary(counts: InMemoryKzCounts, now: datetime = NOW) -> KzUserCountSummary:
    reads: list[datetime] = []

    def clock() -> datetime:
        reads.append(now)
        return now

    summary = asyncio.run(GetKzUserCountSummaryUseCase(counts, clock=clock).execute())
    assert len(reads) == 1
    return summary


def test_without_data_every_figure_is_empty() -> None:
    summary = _summary(InMemoryKzCounts())

    assert summary.last_month == "2026-11"
    assert summary.average_daily_last_month is None
    assert summary.average_monthly_last_6_months is None
    assert summary.months_included == 0
    assert summary.latest_day is None
    assert summary.latest_count is None
    assert summary.rolling_30_day_average is None
    assert summary.alert_threshold == 80_000
    assert summary.threshold_exceeded is False
    assert summary.guest_estimate is None
    assert summary.method_version == ""


def test_the_monthly_average_is_the_mean_of_the_months_daily_counts() -> None:
    november = [
        stored(date(2026, 11, 1), 10, guest_estimate=3),
        stored(date(2026, 11, 2), 11, guest_estimate=None),
        stored(date(2026, 11, 30), 12, guest_estimate=4),
    ]
    outside = [stored(date(2026, 10, 31), 1000), stored(date(2026, 12, 1), 2000)]
    summary = _summary(InMemoryKzCounts([*november, *outside]))

    assert summary.average_daily_last_month == Decimal("11.00")
    assert summary.guest_estimate is not None
    assert summary.guest_estimate.average_daily_last_month == Decimal("3.50")
    assert summary.guest_estimate.views_per_session == 3
    assert summary.latest_day == date(2026, 12, 1)
    assert summary.latest_count == 2000
    assert summary.method_version == METHOD


def test_the_six_month_average_uses_only_the_last_six_complete_months() -> None:
    monthly = {
        "2026-05": 9999,  # seven months back: outside
        "2026-06": 100,
        "2026-08": 200,
        "2026-11": 301,
        "2026-12": 5000,  # current month: outside
    }
    summary = _summary(InMemoryKzCounts(monthly=monthly))

    assert summary.months_included == 3
    assert summary.average_monthly_last_6_months == Decimal("200.33")


def test_the_rolling_average_takes_the_newest_30_rows_and_flags_the_threshold() -> None:
    last = date(2026, 12, 4)
    rows = [stored(last - timedelta(days=offset), 80_001) for offset in range(30)]
    rows.append(stored(last - timedelta(days=30), 0))  # 31st row: outside the window
    summary = _summary(InMemoryKzCounts(rows))

    assert summary.rolling_30_day_average == Decimal("80001.00")
    assert summary.threshold_exceeded is True


def test_exactly_80000_is_not_exceeded() -> None:
    summary = _summary(InMemoryKzCounts([stored(date(2026, 12, 4), 80_000)]))

    assert summary.rolling_30_day_average == Decimal("80000.00")
    assert summary.threshold_exceeded is False
