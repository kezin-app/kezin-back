"""The funnel is built from per-day counter sums only (BRQ-14 4.1, R13, AC11, AC14)."""

from datetime import date

from app.modules.analytics.domain.entities import (
    DailyCounterSum,
    FunnelDay,
    FunnelSteps,
    MetricsPeriod,
)
from app.modules.analytics.domain.enums import CounterName
from app.modules.analytics.domain.rules.funnel import FUNNEL_COUNTERS, build_funnel

PERIOD = MetricsPeriod(first_day=date(2026, 11, 1), last_day=date(2026, 11, 30))


def test_the_funnel_reads_exactly_its_four_counters() -> None:
    assert set(FUNNEL_COUNTERS) == {
        CounterName.EVENT_VIEW,
        CounterName.JOIN,
        CounterName.CONFIRM,
        CounterName.ATTEND,
    }


def test_steps_are_summed_per_day_oldest_first_and_in_total() -> None:
    sums = [
        DailyCounterSum(date(2026, 11, 3), CounterName.JOIN, 4),
        DailyCounterSum(date(2026, 11, 2), CounterName.EVENT_VIEW, 10),
        DailyCounterSum(date(2026, 11, 2), CounterName.ATTEND, 1),
        DailyCounterSum(date(2026, 11, 3), CounterName.EVENT_VIEW, 7),
        DailyCounterSum(date(2026, 11, 3), CounterName.CONFIRM, 2),
    ]

    funnel = build_funnel(PERIOD, sums)

    assert funnel.period == PERIOD
    assert funnel.days == (
        FunnelDay(date(2026, 11, 2), FunnelSteps(view=10, attend=1)),
        FunnelDay(date(2026, 11, 3), FunnelSteps(view=7, join=4, confirm=2)),
    )
    assert funnel.totals == FunnelSteps(view=17, join=4, confirm=2, attend=1)


def test_counters_outside_the_funnel_are_ignored() -> None:
    sums = [
        DailyCounterSum(date(2026, 11, 2), CounterName.SCREEN_VIEW, 99),
        DailyCounterSum(date(2026, 11, 2), CounterName.SHARE_OPENED, 5),
    ]

    funnel = build_funnel(PERIOD, sums)

    assert funnel.days == ()
    assert funnel.totals == FunnelSteps()


def test_no_rows_is_an_empty_funnel_with_zero_totals() -> None:
    funnel = build_funnel(PERIOD, [])

    assert funnel.days == ()
    assert funnel.totals == FunnelSteps(view=0, join=0, confirm=0, attend=0)
