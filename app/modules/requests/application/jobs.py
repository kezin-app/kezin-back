"""Jobs requests declares (requests.md §7). The composition root builds them and the worker
registers them."""

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.events.jobs import JobDefinition
from app.modules.requests.application.use_cases.purge_completed_requests import (
    PurgeCompletedRequestsUseCase,
)
from app.modules.requests.domain.interfaces.repositories import RequestProjectionRepository

logger = logging.getLogger(__name__)

PURGE_COMPLETED_JOB_NAME: Final = "requests.purge_completed"
# Daily at 04:00 Asia/Almaty (UTC+5), written in UTC.
PURGE_COMPLETED_CRON: Final = "0 23 * * *"


def _run_clock(clock: Clock, args: Mapping[str, Any]) -> Clock:
    """A periodic run uses its scheduled tick, so a retry uses the same cutoff."""
    tick = args.get("timestamp")
    if tick is None:
        return clock
    at = datetime.fromtimestamp(int(tick), tz=UTC)
    return lambda: at


def purge_completed_job(
    projection_for: Callable[[AsyncSession], RequestProjectionRepository],
    *,
    clock: Clock = utc_now,
) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        purged = await PurgeCompletedRequestsUseCase(
            projection_for(session), clock=_run_clock(clock, args)
        ).execute()
        logger.info("requests_completed_purged purged=%s", purged)

    return JobDefinition(name=PURGE_COMPLETED_JOB_NAME, handler=run, cron=PURGE_COMPLETED_CRON)
