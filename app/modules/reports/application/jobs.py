"""Jobs reports declares (reports.md §7). The composition root builds them with their
repositories and `app/worker.py` registers them."""

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.media import MediaAttachmentService
from app.common.events.jobs import JobDefinition
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.use_cases.close_answered_cases import (
    CloseAnsweredCasesUseCase,
)
from app.modules.reports.domain.interfaces.repositories import CaseClosingRepository

logger = logging.getLogger(__name__)

CLOSE_ANSWERED_CASES_JOB_NAME: Final = "reports.close_answered_cases"
# Every 15 minutes (reports.md §7).
CLOSE_ANSWERED_CASES_CRON: Final = "*/15 * * * *"


def _run_clock(clock: Clock, args: Mapping[str, Any]) -> Clock:
    """A periodic run uses its scheduled tick, so a retry uses the same cutoff."""
    tick = args.get("timestamp")
    if tick is None:
        return clock
    at = datetime.fromtimestamp(int(tick), tz=UTC)
    return lambda: at


def close_answered_cases_job(
    *,
    cases_for: Callable[[AsyncSession], CaseClosingRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    media: MediaAttachmentService,
    clock: Clock = utc_now,
) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        result = await CloseAnsweredCasesUseCase(
            cases_for(session), media, outbox_for(session), session, clock=_run_clock(clock, args)
        ).execute()
        logger.info(
            "reports_answered_cases_closed closed=%s failed=%s", result.closed, result.failed
        )

    return JobDefinition(
        name=CLOSE_ANSWERED_CASES_JOB_NAME, handler=run, cron=CLOSE_ANSWERED_CASES_CRON
    )
