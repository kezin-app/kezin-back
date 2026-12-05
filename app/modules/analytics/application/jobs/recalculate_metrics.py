"""`analytics.recalculate_metrics` (analytics.md §7; BRQ-13 S8 step 4; BRQ-06 S4 step 2)."""

from collections.abc import Callable, Mapping
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.common.clock import Clock, utc_now
from app.common.contracts.attendance_metrics import AttendanceMetricsReader
from app.common.contracts.event_facts import EventReader
from app.common.events.jobs import JobDefinition
from app.modules.analytics.application.use_cases.recalculate_metrics import (
    RecalculateMetricsUseCase,
)
from app.modules.analytics.domain.interfaces.repositories import (
    EventMetricRepository,
    MetricsStateRepository,
    UnitOfWork,
    WeeklyMetricRepository,
)

RECALCULATE_METRICS_JOB_NAME: Final = "analytics.recalculate_metrics"
# Daily at 22:30 UTC (03:30 in Almaty, UTC+5 all year).
RECALCULATE_METRICS_CRON: Final = "30 22 * * *"


def recalculate_metrics_job(
    *,
    readers_for: Callable[[AsyncSession], AttendanceMetricsReader],
    event_metrics_for: Callable[[AsyncSession], EventMetricRepository],
    weekly_metrics_for: Callable[[AsyncSession], WeeklyMetricRepository],
    state_for: Callable[[AsyncSession], MetricsStateRepository],
    events_for: Callable[[AsyncSession], EventReader],
    unit_of_work_for: Callable[[AsyncSession], UnitOfWork],
    clock: Clock = utc_now,
) -> JobDefinition:
    """Runs on the real clock, not the tick: `last_recalculated_at` is when the run read
    attendances. The job session reads attendances; each week and the final step use a session
    of their own on its engine."""

    async def run(session: AsyncSession, _args: Mapping[str, Any]) -> None:
        engine = session.bind
        if not isinstance(engine, AsyncEngine):
            raise RuntimeError(
                f"{RECALCULATE_METRICS_JOB_NAME} needs a session bound to an engine "
                "to open one session per week"
            )
        await RecalculateMetricsUseCase(
            readers_for(session),
            unit_of_work_for(session),
            async_sessionmaker(engine, expire_on_commit=False),
            event_metrics_for=event_metrics_for,
            weekly_metrics_for=weekly_metrics_for,
            state_for=state_for,
            events_for=events_for,
            unit_of_work_for=unit_of_work_for,
        ).execute(clock())

    return JobDefinition(
        name=RECALCULATE_METRICS_JOB_NAME, handler=run, cron=RECALCULATE_METRICS_CRON
    )
