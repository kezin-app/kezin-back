"""Jobs auth declares (auth.md §7). The composition root builds them with their repositories and
`app/worker.py` registers them."""

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.jobs import JobDefinition
from app.modules.auth.application.clock import Clock, utc_now
from app.modules.auth.application.use_cases.purge_activity_days import PurgeActivityDaysUseCase
from app.modules.auth.domain.repositories import AuthRepository

logger = logging.getLogger(__name__)

PURGE_ACTIVITY_DAYS_JOB_NAME: Final = "auth.purge_activity_days"
# Daily at 22:30 UTC (03:30 in Almaty).
PURGE_ACTIVITY_DAYS_CRON: Final = "30 22 * * *"


def _tick_clock(tick: int) -> Clock:
    """A periodic run purges against its scheduled tick, so a retry uses the same cutoff."""
    at = datetime.fromtimestamp(tick, tz=UTC)
    return lambda: at


def purge_activity_days_job(
    repository_for: Callable[[AsyncSession], AuthRepository], *, clock: Clock = utc_now
) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        tick = args.get("timestamp")
        run_clock = clock if tick is None else _tick_clock(int(tick))
        deleted = await PurgeActivityDaysUseCase(repository_for(session), clock=run_clock).execute()
        logger.info("auth_activity_days_purged deleted=%s", deleted)

    return JobDefinition(
        name=PURGE_ACTIVITY_DAYS_JOB_NAME, handler=run, cron=PURGE_ACTIVITY_DAYS_CRON
    )
