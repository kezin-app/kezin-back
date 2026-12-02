"""Jobs reports declares (reports.md §7). The composition root builds them with their
repositories and `app/worker.py` registers them."""

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.media import MediaAttachmentService
from app.common.contracts.staff_alerts import StaffAlertService
from app.common.events.jobs import JobDefinition
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.use_cases.close_answered_cases import (
    CloseAnsweredCasesUseCase,
)
from app.modules.reports.application.use_cases.dispatch_moderation_actions import (
    DispatchModerationActionsUseCase,
)
from app.modules.reports.application.use_cases.expire_automated_decisions import (
    ExpireAutomatedDecisionsUseCase,
)
from app.modules.reports.application.use_cases.finalize_photo_decisions import (
    FinalizePhotoDecisionsUseCase,
)
from app.modules.reports.application.use_cases.flag_case_deadlines import (
    FlagCaseDeadlinesUseCase,
)
from app.modules.reports.application.use_cases.purge_retained_cases import (
    PurgeRetainedCasesUseCase,
)
from app.modules.reports.domain.interfaces.repositories import (
    AutomatedDecisionRepository,
    CaseClosingRepository,
    DeadlineRepository,
    ModerationActionRepository,
    RetentionRepository,
)

logger = logging.getLogger(__name__)

CLOSE_ANSWERED_CASES_JOB_NAME: Final = "reports.close_answered_cases"
# Every 15 minutes (reports.md §7).
CLOSE_ANSWERED_CASES_CRON: Final = "*/15 * * * *"
DISPATCH_MODERATION_ACTIONS_JOB_NAME: Final = "reports.dispatch_moderation_actions"
# Every minute (reports.md §7).
DISPATCH_MODERATION_ACTIONS_CRON: Final = "* * * * *"
FLAG_CASE_DEADLINES_JOB_NAME: Final = "reports.flag_case_deadlines"
# Every 15 minutes (reports.md §7).
FLAG_CASE_DEADLINES_CRON: Final = "*/15 * * * *"
PURGE_RETAINED_CASES_JOB_NAME: Final = "reports.purge_retained_cases"
# Daily at 03:00 Asia/Almaty (UTC+5), 22:00 UTC (reports.md §7).
PURGE_RETAINED_CASES_CRON: Final = "0 22 * * *"
FINALIZE_PHOTO_DECISIONS_JOB_NAME: Final = "reports.finalize_photo_decisions"
# Hourly (reports.md §7).
FINALIZE_PHOTO_DECISIONS_CRON: Final = "0 * * * *"
EXPIRE_AUTOMATED_DECISIONS_JOB_NAME: Final = "reports.expire_automated_decisions"
# Every 15 minutes (reports.md §7).
EXPIRE_AUTOMATED_DECISIONS_CRON: Final = "*/15 * * * *"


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


def dispatch_moderation_actions_job(
    *,
    actions_for: Callable[[AsyncSession], ModerationActionRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    clock: Clock = utc_now,
) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        result = await DispatchModerationActionsUseCase(
            actions_for(session), outbox_for(session), session, clock=_run_clock(clock, args)
        ).execute()
        if result.started or result.ended or result.age_checks_expired or result.failed:
            logger.info(
                "reports_moderation_actions_dispatched started=%s ended=%s "
                "age_checks_expired=%s failed=%s",
                result.started,
                result.ended,
                result.age_checks_expired,
                result.failed,
            )

    return JobDefinition(
        name=DISPATCH_MODERATION_ACTIONS_JOB_NAME,
        handler=run,
        cron=DISPATCH_MODERATION_ACTIONS_CRON,
    )


def expire_automated_decisions_job(
    *,
    decisions_for: Callable[[AsyncSession], AutomatedDecisionRepository],
    cases_for: Callable[[AsyncSession], CaseClosingRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    media: MediaAttachmentService,
    clock: Clock = utc_now,
) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        result = await ExpireAutomatedDecisionsUseCase(
            decisions_for(session),
            cases_for(session),
            media,
            outbox_for(session),
            session,
            clock=_run_clock(clock, args),
        ).execute()
        if result.lifted or result.failed:
            logger.info(
                "reports_automated_decisions_expired lifted=%s failed=%s",
                result.lifted,
                result.failed,
            )

    return JobDefinition(
        name=EXPIRE_AUTOMATED_DECISIONS_JOB_NAME,
        handler=run,
        cron=EXPIRE_AUTOMATED_DECISIONS_CRON,
    )


def finalize_photo_decisions_job(
    *,
    actions_for: Callable[[AsyncSession], ModerationActionRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    clock: Clock = utc_now,
) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        result = await FinalizePhotoDecisionsUseCase(
            actions_for(session), outbox_for(session), session, clock=_run_clock(clock, args)
        ).execute()
        if result.finalized or result.failed:
            logger.info(
                "reports_photo_decisions_finalized finalized=%s failed=%s",
                result.finalized,
                result.failed,
            )

    return JobDefinition(
        name=FINALIZE_PHOTO_DECISIONS_JOB_NAME,
        handler=run,
        cron=FINALIZE_PHOTO_DECISIONS_CRON,
    )


def flag_case_deadlines_job(
    *,
    deadlines_for: Callable[[AsyncSession], DeadlineRepository],
    alerts: StaffAlertService,
    clock: Clock = utc_now,
) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        result = await FlagCaseDeadlinesUseCase(
            deadlines_for(session), alerts, session, clock=_run_clock(clock, args)
        ).execute()
        if result.alerted or result.overdue or result.failed:
            logger.info(
                "reports_case_deadlines_flagged alerted=%s overdue=%s failed=%s",
                result.alerted,
                result.overdue,
                result.failed,
            )

    return JobDefinition(
        name=FLAG_CASE_DEADLINES_JOB_NAME, handler=run, cron=FLAG_CASE_DEADLINES_CRON
    )


def purge_retained_cases_job(
    *,
    retention_for: Callable[[AsyncSession], RetentionRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    clock: Clock = utc_now,
) -> JobDefinition:
    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        await PurgeRetainedCasesUseCase(
            retention_for(session), outbox_for(session), session, clock=_run_clock(clock, args)
        ).execute()

    return JobDefinition(
        name=PURGE_RETAINED_CASES_JOB_NAME, handler=run, cron=PURGE_RETAINED_CASES_CRON
    )
