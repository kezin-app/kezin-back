"""Jobs incidents declares (incidents.md §7; SPEC DEC-I1). The composition root builds them
with their repositories and `app/worker.py` registers them."""

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.staff_alerts import StaffAlertService
from app.common.events.jobs import JobDefinition
from app.modules.incidents.application.use_cases.erase_notice_recipients import (
    EraseNoticeRecipientsUseCase,
)
from app.modules.incidents.application.use_cases.flag_incident_deadlines import (
    FlagIncidentDeadlinesUseCase,
)
from app.modules.incidents.domain.interfaces.repositories import (
    IncidentDeadlineRepository,
    NoticeRecipientRepository,
)

logger = logging.getLogger(__name__)

FLAG_DEADLINES_JOB_NAME: Final = "incidents.flag_deadlines"
# Every 15 minutes (incidents.md §7).
FLAG_DEADLINES_CRON: Final = "*/15 * * * *"
ERASE_NOTICE_RECIPIENTS_JOB_NAME: Final = "incidents.erase_notice_recipients"
# Daily at 03:45 Asia/Almaty (UTC+5), 22:45 UTC (SPEC DEC-I1; incidents-design.md).
ERASE_NOTICE_RECIPIENTS_CRON: Final = "45 22 * * *"


def _run_clock(clock: Clock, args: Mapping[str, Any]) -> Clock:
    """A periodic run uses its scheduled tick, so a retry uses the same cutoff."""
    tick = args.get("timestamp")
    if tick is None:
        return clock
    at = datetime.fromtimestamp(int(tick), tz=UTC)
    return lambda: at


def flag_deadlines_job(
    *,
    deadlines_for: Callable[[AsyncSession], IncidentDeadlineRepository],
    alerts: StaffAlertService,
    clock: Clock = utc_now,
) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        result = await FlagIncidentDeadlinesUseCase(
            deadlines_for(session), alerts, session, clock=_run_clock(clock, args)
        ).execute()
        if result.deadline_75 or result.overdue:
            logger.info(
                "incidents_deadlines_flagged deadline_75=%s overdue=%s",
                result.deadline_75,
                result.overdue,
            )

    return JobDefinition(name=FLAG_DEADLINES_JOB_NAME, handler=run, cron=FLAG_DEADLINES_CRON)


def erase_notice_recipients_job(
    *,
    notices_for: Callable[[AsyncSession], NoticeRecipientRepository],
    clock: Clock = utc_now,
) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        erased = await EraseNoticeRecipientsUseCase(
            notices_for(session), clock=_run_clock(clock, args)
        ).execute()
        if erased:
            logger.info("incidents_notice_recipients_erased notices=%s", erased)

    return JobDefinition(
        name=ERASE_NOTICE_RECIPIENTS_JOB_NAME,
        handler=run,
        cron=ERASE_NOTICE_RECIPIENTS_CRON,
    )
