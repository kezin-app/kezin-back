"""Jobs events declares (events.md §6.3). The composition root builds them with their
repositories and lists them in `build_module_jobs()`."""

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.common.clock import Clock, utc_now
from app.common.contracts.participation_terms import ParticipationTermsService
from app.common.events.jobs import JobDefinition
from app.common.events.outbox import EventOutbox
from app.modules.events.application.use_cases.auto_approve_event_review import (
    AutoApproveEventReviewUseCase,
)
from app.modules.events.application.use_cases.complete_finished_event import (
    CompleteFinishedEventUseCase,
)
from app.modules.events.application.use_cases.emit_event_started import EmitEventStartedUseCase
from app.modules.events.domain.interfaces.repositories import EventLifecycleRepository
from app.modules.events.domain.rules.lifecycle import COMPLETION_DELAY

logger = logging.getLogger(__name__)

AUTO_APPROVE_OVERDUE_REVIEWS_JOB_NAME: Final = "events.auto_approve_overdue_reviews"
AUTO_APPROVE_OVERDUE_REVIEWS_CRON: Final = "*/5 * * * *"
EMIT_STARTED_JOB_NAME: Final = "events.emit_started"
EMIT_STARTED_CRON: Final = "* * * * *"
COMPLETE_FINISHED_JOB_NAME: Final = "events.complete_finished"
COMPLETE_FINISHED_CRON: Final = "*/5 * * * *"
BATCH_LIMIT: Final = 100


def _run_clock(clock: Clock, args: Mapping[str, Any]) -> Clock:
    """A periodic run uses its scheduled tick, so a retry uses the same cutoff."""
    tick = args.get("timestamp")
    if tick is None:
        return clock
    at = datetime.fromtimestamp(int(tick), tz=UTC)
    return lambda: at


def auto_approve_overdue_reviews_job(
    *,
    events_for: Callable[[AsyncSession], EventLifecycleRepository],
    terms: ParticipationTermsService,
    outbox_for: Callable[[AsyncSession], EventOutbox],
    clock: Clock = utc_now,
) -> JobDefinition:
    """`events.auto_approve_overdue_reviews`: lists the events whose review passed 24 hours,
    then publishes each in a session of its own, committed on its own, so one failing event
    never undoes another and the next run retries it. Each run re-reads its event under the row
    lock and only acts while that review round is still open."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        now = _run_clock(clock, args)()
        candidates = await events_for(session).list_overdue_reviews(now, BATCH_LIMIT)
        engine = session.bind
        if not isinstance(engine, AsyncEngine):
            raise RuntimeError(f"{AUTO_APPROVE_OVERDUE_REVIEWS_JOB_NAME} needs an engine session")
        session_maker = async_sessionmaker(engine, expire_on_commit=False)
        approved = failed = 0
        for event_id, review_round in candidates:
            try:
                async with session_maker() as item_session:
                    done = await _approve(
                        item_session, event_id, review_round, events_for, terms, outbox_for, now
                    )
                    await item_session.commit()
                approved += 1 if done else 0
            except Exception:
                failed += 1
                logger.exception("events_auto_approve_item_failed event_id=%s", event_id)
        logger.info(
            "events_auto_approve_ran candidates=%s approved=%s failed=%s",
            len(candidates),
            approved,
            failed,
        )

    return JobDefinition(
        name=AUTO_APPROVE_OVERDUE_REVIEWS_JOB_NAME,
        handler=run,
        cron=AUTO_APPROVE_OVERDUE_REVIEWS_CRON,
    )


async def _approve(
    session: AsyncSession,
    event_id: UUID,
    review_round: int,
    events_for: Callable[[AsyncSession], EventLifecycleRepository],
    terms: ParticipationTermsService,
    outbox_for: Callable[[AsyncSession], EventOutbox],
    now: datetime,
) -> bool:
    return await AutoApproveEventReviewUseCase(
        events_for(session), terms, outbox_for(session), session, lambda: now
    ).execute(event_id, review_round)


async def _each_in_own_session(
    session: AsyncSession,
    job_name: str,
    event_ids: Sequence[UUID],
    handle: Callable[[AsyncSession, UUID], Awaitable[bool]],
) -> None:
    """Runs `handle` for each event in a session of its own, committed on its own, so one
    failing event never undoes another and the next run retries it (`outbox-jobs.md`)."""
    engine = session.bind
    if not isinstance(engine, AsyncEngine):
        raise RuntimeError(f"{job_name} needs an engine session")
    session_maker = async_sessionmaker(engine, expire_on_commit=False)
    done = failed = 0
    for event_id in event_ids:
        try:
            async with session_maker() as item_session:
                acted = await handle(item_session, event_id)
                await item_session.commit()
            done += 1 if acted else 0
        except Exception:
            failed += 1
            logger.exception("events_job_item_failed job=%s event_id=%s", job_name, event_id)
    logger.info(
        "events_job_ran job=%s candidates=%s done=%s failed=%s",
        job_name,
        len(event_ids),
        done,
        failed,
    )


def emit_started_job(
    *,
    events_for: Callable[[AsyncSession], EventLifecycleRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
    clock: Clock = utc_now,
) -> JobDefinition:
    """`events.emit_started` (every minute): `events.event.started` once per published event
    whose start came (events.md §6.3; `_lifecycle.md` T9)."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        now = _run_clock(clock, args)()
        candidates = await events_for(session).list_start_due(now, BATCH_LIMIT)
        await session.rollback()

        async def handle(item_session: AsyncSession, event_id: UUID) -> bool:
            return await EmitEventStartedUseCase(
                events_for(item_session), outbox_for(item_session), lambda: now
            ).execute(event_id)

        await _each_in_own_session(session, EMIT_STARTED_JOB_NAME, candidates, handle)

    return JobDefinition(name=EMIT_STARTED_JOB_NAME, handler=run, cron=EMIT_STARTED_CRON)


def complete_finished_job(
    *,
    events_for: Callable[[AsyncSession], EventLifecycleRepository],
    terms: ParticipationTermsService,
    outbox_for: Callable[[AsyncSession], EventOutbox],
    clock: Clock = utc_now,
) -> JobDefinition:
    """`events.complete_finished` (every 5 minutes): a published event becomes `completed`
    24 hours after its end (events.md §6.3; `_lifecycle.md` T11; BRQ-04 AC13)."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        now = _run_clock(clock, args)()
        candidates = await events_for(session).list_completion_due(
            now - COMPLETION_DELAY, BATCH_LIMIT
        )
        await session.rollback()

        async def handle(item_session: AsyncSession, event_id: UUID) -> bool:
            return await CompleteFinishedEventUseCase(
                events_for(item_session), terms, outbox_for(item_session), item_session, lambda: now
            ).execute(event_id)

        await _each_in_own_session(session, COMPLETE_FINISHED_JOB_NAME, candidates, handle)

    return JobDefinition(name=COMPLETE_FINISHED_JOB_NAME, handler=run, cron=COMPLETE_FINISHED_CRON)
