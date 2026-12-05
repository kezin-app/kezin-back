"""The view -> join -> confirm -> attend funnel from the daily counters (analytics.admin.yaml
`admin_analytics_get_funnel`; BRQ-14 4.1, S4, R13, AC11, AC14). Sums of counters, never people:
no per-user funnel or retention exists (BRQ-14 §5)."""

from collections.abc import Iterable
from dataclasses import replace
from datetime import date
from typing import Final

from app.modules.analytics.domain.entities import (
    DailyCounterSum,
    Funnel,
    FunnelDay,
    FunnelSteps,
    MetricsPeriod,
)
from app.modules.analytics.domain.enums import CounterName

FUNNEL_STEPS: Final[dict[CounterName, str]] = {
    CounterName.EVENT_VIEW: "view",
    CounterName.JOIN: "join",
    CounterName.CONFIRM: "confirm",
    CounterName.ATTEND: "attend",
}
FUNNEL_COUNTERS: Final = tuple(FUNNEL_STEPS)


def _added(steps: FunnelSteps, name: CounterName, total: int) -> FunnelSteps:
    field = FUNNEL_STEPS[name]
    return replace(steps, **{field: getattr(steps, field) + total})


def build_funnel(period: MetricsPeriod, sums: Iterable[DailyCounterSum]) -> Funnel:
    """Per-day steps (only days with a funnel counter row, oldest first) and their totals.
    Sums of counter names outside the funnel are ignored."""
    by_day: dict[date, FunnelSteps] = {}
    totals = FunnelSteps()
    for item in sums:
        if item.name not in FUNNEL_STEPS:
            continue
        by_day[item.day] = _added(by_day.get(item.day, FunnelSteps()), item.name, item.total)
        totals = _added(totals, item.name, item.total)
    days = tuple(FunnelDay(day=day, steps=by_day[day]) for day in sorted(by_day))
    return Funnel(period=period, totals=totals, days=days)
