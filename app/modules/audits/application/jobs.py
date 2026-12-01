"""Jobs audits declares (`audits.md` §7; BRQ-13 R6, R7; D-28). The composition root builds them
with their repositories and `app/worker.py` registers them."""

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.staff_alerts import StaffAlertService
from app.common.events.jobs import JobDefinition
from app.modules.audits.application.use_cases.purge_access_log import PurgeAccessLogUseCase
from app.modules.audits.application.use_cases.verify_chain import VerifyChainUseCase
from app.modules.audits.domain.interfaces.repositories import (
    AuditAccessRepository,
    AuditChainRepository,
)

logger = logging.getLogger(__name__)

PURGE_ACCESS_LOG_JOB_NAME: Final = "audits.purge_access_log"
# Daily at 23:00 UTC (04:00 in Almaty).
PURGE_ACCESS_LOG_CRON: Final = "0 23 * * *"
VERIFY_CHAIN_JOB_NAME: Final = "audits.verify_chain"
# Daily at 23:30 UTC (04:30 in Almaty).
VERIFY_CHAIN_CRON: Final = "30 23 * * *"


def _run_clock(clock: Clock, args: Mapping[str, Any]) -> Clock:
    """A periodic run works against its scheduled tick, so a retry uses the same day."""
    tick = args.get("timestamp")
    if tick is None:
        return clock
    at = datetime.fromtimestamp(int(tick), tz=UTC)
    return lambda: at


def purge_access_log_job(
    repository_for: Callable[[AsyncSession], AuditAccessRepository], *, clock: Clock = utc_now
) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        deleted = await PurgeAccessLogUseCase(
            repository_for(session), clock=_run_clock(clock, args)
        ).execute()
        logger.info("audit_access_log_purged deleted=%s", deleted)

    return JobDefinition(name=PURGE_ACCESS_LOG_JOB_NAME, handler=run, cron=PURGE_ACCESS_LOG_CRON)


def verify_chain_job(
    repository_for: Callable[[AsyncSession], AuditChainRepository],
    alerts: StaffAlertService,
    *,
    clock: Clock = utc_now,
) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        await VerifyChainUseCase(
            repository_for(session), alerts, clock=_run_clock(clock, args)
        ).execute(session)

    return JobDefinition(name=VERIFY_CHAIN_JOB_NAME, handler=run, cron=VERIFY_CHAIN_CRON)
