from collections.abc import Iterable
from datetime import date, datetime

from app.modules.analytics.domain.interfaces.repositories import (
    EventMetricRepository,
    WeeklyMetricRepository,
)
from app.modules.analytics.domain.rules.metric_rates import weekly_attended_participations


async def recompute_weeks(
    event_metrics: EventMetricRepository,
    weekly_metrics: WeeklyMetricRepository,
    week_starts: Iterable[date],
    now: datetime,
) -> None:
    """Recompute Weekly Attended Participations of each week from its event rows, closed weeks
    included (BRQ-06 R7, A8). Weeks are locked in ascending order after the caller's event lock.
    A week with nothing recorded is stored as 0 only when it already has a row; otherwise no row is
    created (BRQ-13 A23: an empty list)."""
    for week_start in sorted(set(week_starts)):
        await weekly_metrics.lock_week(week_start)
        total = weekly_attended_participations(await event_metrics.list_week_counts(week_start))
        stored = await weekly_metrics.get(week_start)
        if stored == total or (stored is None and total == 0):
            continue
        await weekly_metrics.save(week_start, total, now)
