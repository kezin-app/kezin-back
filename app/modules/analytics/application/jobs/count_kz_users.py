"""`analytics.count_kz_users` (analytics.md §7; BRQ-13 S4 steps 1-2, A13, AC10)."""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.common.clock import Clock, utc_now
from app.common.contracts.active_users import ActiveUserCountReader
from app.common.contracts.staff_alerts import StaffAlertService
from app.common.events.jobs import JobDefinition
from app.modules.analytics.application.use_cases.count_kz_users import CountKzUsersUseCase
from app.modules.analytics.domain.interfaces.repositories import KzCountRepository, UnitOfWork
from app.modules.analytics.domain.rules.kz_counts import analytics_day

COUNT_KZ_USERS_JOB_NAME: Final = "analytics.count_kz_users"
# Daily at 19:15 UTC (00:15 in Almaty, UTC+5 all year).
COUNT_KZ_USERS_CRON: Final = "15 19 * * *"


def count_kz_users_job(
    *,
    counts_for: Callable[[AsyncSession], KzCountRepository],
    readers_for: Callable[[AsyncSession], ActiveUserCountReader],
    unit_of_work_for: Callable[[AsyncSession], UnitOfWork],
    alerts: StaffAlertService,
    clock: Clock = utc_now,
) -> JobDefinition:
    """The day to count comes from the run's scheduled tick (a retry counts the same days); a
    run without a tick (`make job-run`) uses the clock. Each day, the month and the alert check
    use a session of their own on the job session's engine."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        engine = session.bind
        if not isinstance(engine, AsyncEngine):
            raise RuntimeError(
                f"{COUNT_KZ_USERS_JOB_NAME} needs a session bound to an engine "
                "to open one session per day"
            )
        tick = args.get("timestamp")
        run_at = clock() if tick is None else datetime.fromtimestamp(int(tick), tz=UTC)
        await CountKzUsersUseCase(
            counts_for(session),
            unit_of_work_for(session),
            async_sessionmaker(engine, expire_on_commit=False),
            counts_for=counts_for,
            readers_for=readers_for,
            unit_of_work_for=unit_of_work_for,
            alerts=alerts,
            clock=clock,
        ).execute(analytics_day(run_at))

    return JobDefinition(name=COUNT_KZ_USERS_JOB_NAME, handler=run, cron=COUNT_KZ_USERS_CRON)
