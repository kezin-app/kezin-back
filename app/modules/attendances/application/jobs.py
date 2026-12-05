"""Jobs attendances declares (attendances.md §7; CAP-7). The composition root builds them with
their repositories and readers, and `app/worker.py` registers them.

The two timed jobs are requested by the event lifecycle subscribers (story 17-2) with the
scheduled time in their args and in the queueing lock; a run whose time no longer matches the
event is a no-op (`_lifecycle.md` rule 4). `attendances.sweep` is the safety net for a missed or
failed run, including those that fired under the 17-2 placeholder handlers (D-ATT-5).
"""

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.events.jobs import JobDefinition
from app.common.events.outbox import EventOutbox
from app.modules.attendances.application.use_cases.create_author_record import (
    CreateAuthorRecordUseCase,
)
from app.modules.attendances.application.use_cases.evaluate_recording import (
    EvaluateRecordingUseCase,
)
from app.modules.attendances.domain.interfaces.repositories import (
    AttendanceEventStateRepository,
    AttendanceRecordRepository,
)
from app.modules.attendances.domain.rules.recording_schedule import (
    EVALUATION_DELAY,
    SWEEP_LOOKBACK,
)

logger = logging.getLogger(__name__)

CREATE_AUTHOR_RECORD_JOB_NAME: Final = "attendances.create_author_record"
EVALUATE_RECORDING_JOB_NAME: Final = "attendances.evaluate_recording"
SWEEP_JOB_NAME: Final = "attendances.sweep"
SWEEP_CRON: Final = "*/5 * * * *"
SWEEP_BATCH_LIMIT: Final = 100

StatesFor = Callable[[AsyncSession], AttendanceEventStateRepository]
RecordsFor = Callable[[AsyncSession], AttendanceRecordRepository]
EventsFor = Callable[[AsyncSession], EventReader]
MembershipsFor = Callable[[AsyncSession], EventMembershipReader]
OutboxFor = Callable[[AsyncSession], EventOutbox]


def create_author_record_job(
    *,
    states_for: StatesFor,
    records_for: RecordsFor,
    events_for: EventsFor,
    outbox_for: OutboxFor,
    clock: Clock = utc_now,
) -> JobDefinition:
    """On request, scheduled at the event's start; args `event_id` and `start_at`."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        event_id = UUID(str(args["event_id"]))
        created = await CreateAuthorRecordUseCase(
            states_for(session),
            records_for(session),
            events_for(session),
            outbox_for(session),
            clock,
        ).execute(event_id, datetime.fromisoformat(str(args["start_at"])))
        logger.info("attendances_author_record_run event_id=%s created=%s", event_id, created)

    return JobDefinition(name=CREATE_AUTHOR_RECORD_JOB_NAME, handler=run)


def evaluate_recording_job(
    *,
    states_for: StatesFor,
    records_for: RecordsFor,
    events_for: EventsFor,
    memberships_for: MembershipsFor,
    outbox_for: OutboxFor,
    clock: Clock = utc_now,
) -> JobDefinition:
    """On request, scheduled at the event's end + 24 h; args `event_id` and `end_at`."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        event_id = UUID(str(args["event_id"]))
        evaluated = await EvaluateRecordingUseCase(
            states_for(session),
            records_for(session),
            events_for(session),
            memberships_for(session),
            outbox_for(session),
            clock,
        ).execute(event_id, datetime.fromisoformat(str(args["end_at"])))
        logger.info("attendances_evaluation_run event_id=%s evaluated=%s", event_id, evaluated)

    return JobDefinition(name=EVALUATE_RECORDING_JOB_NAME, handler=run)


def sweep_job(
    *,
    states_for: StatesFor,
    records_for: RecordsFor,
    events_for: EventsFor,
    memberships_for: MembershipsFor,
    outbox_for: OutboxFor,
    clock: Clock = utc_now,
) -> JobDefinition:
    """Every 5 minutes (UTC): runs the author record and the evaluation for the events whose
    run is due within `SWEEP_LOOKBACK` and has not happened, with the same fire-time checks but
    no scheduled time (the current event times decide). Each event runs in a session of its
    own, committed on its own, so one failing event never undoes another and the next tick
    retries it."""

    async def run(session: AsyncSession, args: Mapping[str, Any]) -> None:
        tick = args.get("timestamp")
        now = clock() if tick is None else datetime.fromtimestamp(int(tick), tz=UTC)
        states = states_for(session)
        author_due = await states.list_author_record_due(
            start_from=now - SWEEP_LOOKBACK, start_to=now, limit=SWEEP_BATCH_LIMIT
        )
        evaluation_due = await states.list_evaluation_due(
            end_from=now - EVALUATION_DELAY - SWEEP_LOOKBACK,
            end_to=now - EVALUATION_DELAY,
            limit=SWEEP_BATCH_LIMIT,
        )
        await session.rollback()
        engine = session.bind
        if not isinstance(engine, AsyncEngine):
            raise RuntimeError(f"{SWEEP_JOB_NAME} needs an engine session")
        session_maker = async_sessionmaker(engine, expire_on_commit=False)

        async def author(item: AsyncSession, event_id: UUID) -> bool:
            return await CreateAuthorRecordUseCase(
                states_for(item), records_for(item), events_for(item), outbox_for(item), lambda: now
            ).execute(event_id)

        async def evaluation(item: AsyncSession, event_id: UUID) -> bool:
            return await EvaluateRecordingUseCase(
                states_for(item),
                records_for(item),
                events_for(item),
                memberships_for(item),
                outbox_for(item),
                lambda: now,
            ).execute(event_id)

        authored = await _run_each(session_maker, author_due, author, "author_record")
        evaluated = await _run_each(session_maker, evaluation_due, evaluation, "evaluation")
        logger.info(
            "attendances_swept author_due=%s authored=%s evaluation_due=%s evaluated=%s",
            len(author_due),
            authored,
            len(evaluation_due),
            evaluated,
        )

    return JobDefinition(name=SWEEP_JOB_NAME, handler=run, cron=SWEEP_CRON)


async def _run_each(
    session_maker: async_sessionmaker[AsyncSession],
    event_ids: Sequence[UUID],
    step: Callable[[AsyncSession, UUID], Awaitable[bool]],
    kind: str,
) -> int:
    done = 0
    for event_id in event_ids:
        try:
            async with session_maker() as item_session:
                done += 1 if await step(item_session, event_id) else 0
                await item_session.commit()
        except Exception:
            logger.exception("attendances_sweep_failed kind=%s event_id=%s", kind, event_id)
    return done
