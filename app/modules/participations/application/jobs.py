import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.common.clock import Clock, utc_now
from app.common.contracts.automated_decisions import AutomatedDecisionService
from app.common.contracts.event_facts import EventReader
from app.common.events.jobs import JobDefinition
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.use_cases.process_event_start import (
    ProcessEventStartUseCase,
)
from app.modules.participations.application.use_cases.promote_waitlist import (
    PromoteWaitlistUseCase,
)
from app.modules.participations.application.use_cases.recalculate_reliability import (
    RecalculateReliabilityUseCase,
)
from app.modules.participations.domain.events import (
    PROCESS_EVENT_START_JOB_NAME,
    PROMOTE_WAITLIST_JOB_NAME,
    RECALCULATE_RELIABILITY_JOB_NAME,
    SWEEP_EVENT_STARTS_JOB_NAME,
)
from app.modules.participations.domain.interfaces.repositories import (
    ParticipationRepository,
    ReliabilityRepository,
)

logger = logging.getLogger(__name__)

SWEEP_EVENT_STARTS_CRON: Final = "* * * * *"
SWEEP_BATCH_LIMIT: Final = 100


def promote_waitlist_job(
    *,
    participations_for: Callable[[AsyncSession], ParticipationRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    clock: Clock = utc_now,
) -> JobDefinition:
    """On request, with arg `event_id`; requested by every use case that frees a seat and by a
    capacity increase. The worker commits the session."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        await PromoteWaitlistUseCase(
            participations_for(session), outbox_for(session), clock
        ).execute(UUID(str(args["event_id"])))

    return JobDefinition(name=PROMOTE_WAITLIST_JOB_NAME, handler=run)


def process_event_start_job(
    *,
    participations_for: Callable[[AsyncSession], ParticipationRepository],
    events_for: Callable[[AsyncSession], EventReader],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    clock: Clock = utc_now,
) -> JobDefinition:
    """On request at the event start, with args `event_id` and `start_at`; requested only by
    `apply_event_terms`. The worker commits the session."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        await ProcessEventStartUseCase(
            participations_for(session), events_for(session), outbox_for(session), clock
        ).execute(UUID(str(args["event_id"])), datetime.fromisoformat(str(args["start_at"])))

    return JobDefinition(name=PROCESS_EVENT_START_JOB_NAME, handler=run)


def sweep_event_starts_job(
    *,
    participations_for: Callable[[AsyncSession], ParticipationRepository],
    events_for: Callable[[AsyncSession], EventReader],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    clock: Clock = utc_now,
) -> JobDefinition:
    """Every minute: the safety net for a missed start job. Each due event is processed in a
    session of its own, committed on its own, so one failing event never undoes another and the
    next run retries it."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        tick = args.get("timestamp")
        now = clock() if tick is None else datetime.fromtimestamp(int(tick), tz=UTC)
        due = await participations_for(session).list_start_due(now, SWEEP_BATCH_LIMIT)
        await session.rollback()
        engine = session.bind
        if not isinstance(engine, AsyncEngine):
            raise RuntimeError(f"{SWEEP_EVENT_STARTS_JOB_NAME} needs an engine session")
        session_maker = async_sessionmaker(engine, expire_on_commit=False)
        processed = failed = 0
        for event_id in due:
            try:
                async with session_maker() as item_session:
                    done = await ProcessEventStartUseCase(
                        participations_for(item_session),
                        events_for(item_session),
                        outbox_for(item_session),
                        lambda: now,
                    ).execute(event_id)
                    await item_session.commit()
                processed += 1 if done else 0
            except Exception:
                failed += 1
                logger.exception("participations_event_start_failed event_id=%s", event_id)
        logger.info(
            "participations_event_starts_swept due=%s processed=%s failed=%s",
            len(due),
            processed,
            failed,
        )

    return JobDefinition(
        name=SWEEP_EVENT_STARTS_JOB_NAME, handler=run, cron=SWEEP_EVENT_STARTS_CRON
    )


def recalculate_reliability_job(
    *,
    reliability_for: Callable[[AsyncSession], ReliabilityRepository],
    decisions: AutomatedDecisionService,
    clock: Clock = utc_now,
) -> JobDefinition:
    """On request, with arg `user_id`; requested by the consumers of the attendances evaluation
    events. The worker commits the session."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        await RecalculateReliabilityUseCase(
            reliability_for(session), decisions, session, clock
        ).execute(UUID(str(args["user_id"])))

    return JobDefinition(name=RECALCULATE_RELIABILITY_JOB_NAME, handler=run)
