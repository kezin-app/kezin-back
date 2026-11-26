"""Jobs auth declares (auth.md §7). The composition root builds them with their repositories and
`app/worker.py` registers them."""

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.events.jobs import JobDefinition
from app.modules.auth.application.dto import UnitOfWork
from app.modules.auth.application.use_cases.purge_activity_days import PurgeActivityDaysUseCase
from app.modules.auth.application.use_cases.purge_expired_sessions import (
    PurgeExpiredSessionsUseCase,
)
from app.modules.auth.domain.interfaces.repositories import AuthRepository

logger = logging.getLogger(__name__)

PURGE_ACTIVITY_DAYS_JOB_NAME: Final = "auth.purge_activity_days"
# Daily at 22:30 UTC (03:30 in Almaty).
PURGE_ACTIVITY_DAYS_CRON: Final = "30 22 * * *"
PURGE_EXPIRED_SESSIONS_JOB_NAME: Final = "auth.purge_expired_sessions"
# Daily at 22:00 UTC (03:00 in Almaty).
PURGE_EXPIRED_SESSIONS_CRON: Final = "0 22 * * *"


def _tick_clock(tick: int) -> Clock:
    """A periodic run purges against its scheduled tick, so a retry uses the same cutoff."""
    at = datetime.fromtimestamp(tick, tz=UTC)
    return lambda: at


def _run_clock(clock: Clock, args: Mapping[str, Any]) -> Clock:
    tick = args.get("timestamp")
    return clock if tick is None else _tick_clock(int(tick))


def purge_activity_days_job(
    repository_for: Callable[[AsyncSession], AuthRepository], *, clock: Clock = utc_now
) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        deleted = await PurgeActivityDaysUseCase(
            repository_for(session), clock=_run_clock(clock, args)
        ).execute()
        logger.info("auth_activity_days_purged deleted=%s", deleted)

    return JobDefinition(
        name=PURGE_ACTIVITY_DAYS_JOB_NAME, handler=run, cron=PURGE_ACTIVITY_DAYS_CRON
    )


def purge_expired_sessions_job(
    repository_for: Callable[[AsyncSession], AuthRepository],
    unit_of_work_for: Callable[[AsyncSession], UnitOfWork],
    *,
    clock: Clock = utc_now,
) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        deleted = await PurgeExpiredSessionsUseCase(
            repository_for(session), unit_of_work_for(session), clock=_run_clock(clock, args)
        ).execute()
        logger.info("auth_expired_sessions_purged deleted=%s", deleted)

    return JobDefinition(
        name=PURGE_EXPIRED_SESSIONS_JOB_NAME, handler=run, cron=PURGE_EXPIRED_SESSIONS_CRON
    )
