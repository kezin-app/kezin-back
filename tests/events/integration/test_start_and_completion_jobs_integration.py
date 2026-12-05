"""The jobs `events.emit_started` and `events.complete_finished` (events.md §6.3;
`_lifecycle.md` T9, T11; BRQ-04 4.6, AC13, A6; BRQ-06 R11; BRQ-05 A7; BRQ-07 R11).

Each run is driven with the scheduled tick as its clock, as the worker passes it; no assertion is
made on how many runs happened (retro P5)."""

import asyncio
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.dependencies import build_module_jobs
from app.core.outbox.models import OutboxEventModel
from app.modules.events.domain.enums import EventState
from app.modules.events.infrastructure.persistence.sqlalchemy_models import (
    EventModel,
    EventStateTransitionModel,
)
from tests.factories.events import seed_event

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
TICK = datetime.now(UTC).replace(microsecond=0)
STARTED_KEYS = {"event_id", "organizer_id", "type", "occurred_at", "start_at"}
COMPLETED_KEYS = {"event_id", "organizer_id", "type", "occurred_at", "end_at", "completed_at"}


def _run(maker: SessionMaker, scenario: Callable[[Any], Coroutine[Any, Any, Any]]) -> Any:
    async def runner() -> Any:
        engine = create_async_engine(maker.kw["bind"].url, poolclass=NullPool)
        try:
            return await scenario(engine)
        finally:
            await engine.dispose()

    return asyncio.run(runner())


async def _tick(engine: Any, job_name: str, at: datetime = TICK) -> None:
    job = {job.name: job for job in build_module_jobs()}[job_name]
    async with AsyncSession(engine) as session:
        await job.handler(session, {"timestamp": int(at.timestamp())})
        await session.commit()


async def _seed(engine: Any, **options: Any) -> UUID:
    options.setdefault("end_at", options["start_at"] + timedelta(hours=3))
    async with AsyncSession(engine, expire_on_commit=False) as session:
        event = await seed_event(session, **options)
        await session.commit()
        return event.id


async def _row(engine: Any, event_id: UUID) -> EventModel:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        return (
            await session.execute(select(EventModel).where(EventModel.id == event_id))
        ).scalar_one()


async def _outbox(engine: Any, event_id: UUID) -> list[tuple[str, dict[str, Any]]]:
    async with AsyncSession(engine) as session:
        rows = await session.execute(
            select(OutboxEventModel)
            .where(OutboxEventModel.payload["event_id"].astext == str(event_id))
            .order_by(OutboxEventModel.aggregate_seq)
        )
        return [(row.name, dict(row.payload)) for row in rows.scalars()]


def test_started_is_emitted_once_for_a_published_event_and_skipped_for_the_others(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario(engine: Any) -> Any:
        started = TICK - timedelta(minutes=1)
        due = await _seed(engine, state=EventState.PUBLISHED, start_at=started)
        later = await _seed(engine, state=EventState.PUBLISHED, start_at=TICK + timedelta(hours=1))
        frozen = await _seed(engine, state=EventState.HIDDEN, start_at=started)
        cancelled = await _seed(engine, state=EventState.CANCELLED, start_at=started)
        await _tick(engine, "events.emit_started")
        await _tick(engine, "events.emit_started", TICK + timedelta(minutes=1))
        return (
            await _row(engine, due),
            await _outbox(engine, due),
            [await _outbox(engine, event_id) for event_id in (later, frozen, cancelled)],
            [(await _row(engine, event_id)).started_emitted_at for event_id in (later, frozen)],
        )

    row, outbox, others, others_started = _run(integration_session_maker, scenario)

    assert row.started_emitted_at == TICK
    assert row.state == "published"
    assert [name for name, _ in outbox] == ["events.event.started"]
    assert set(outbox[0][1]) == STARTED_KEYS
    assert all(not events for events in others)
    assert others_started == [None, None]


def test_a_published_event_completes_24_hours_after_its_end_and_a_frozen_one_stays_frozen(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario(engine: Any) -> Any:
        old_start = TICK - timedelta(hours=28)
        finished = await _seed(engine, state=EventState.PUBLISHED, start_at=old_start)
        recent = await _seed(engine, state=EventState.PUBLISHED, start_at=TICK - timedelta(hours=6))
        frozen = await _seed(
            engine, state=EventState.DRAFT, ever_published=True, start_at=old_start
        )
        await _tick(engine, "events.complete_finished")
        await _tick(engine, "events.complete_finished", TICK + timedelta(minutes=5))
        async with AsyncSession(engine) as session:
            history = (
                await session.execute(
                    select(EventStateTransitionModel)
                    .where(EventStateTransitionModel.event_id == finished)
                    .order_by(EventStateTransitionModel.created_at)
                )
            ).scalars()
            last = list(history)[-1]
        return (
            await _row(engine, finished),
            await _outbox(engine, finished),
            (last.from_state, last.to_state, last.actor_kind),
            (await _row(engine, recent)).state,
            (await _row(engine, frozen)).state,
        )

    row, outbox, transition, recent, frozen = _run(integration_session_maker, scenario)

    assert (row.state, row.completed_at) == ("completed", TICK)
    assert [name for name, _ in outbox] == ["events.event.completed"]
    assert set(outbox[0][1]) == COMPLETED_KEYS
    assert transition == ("published", "completed", "system")
    assert (recent, frozen) == ("published", "draft")


def test_a_row_another_transaction_holds_is_skipped_and_picked_up_by_the_next_run(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario(engine: Any) -> Any:
        due = await _seed(engine, state=EventState.PUBLISHED, start_at=TICK - timedelta(minutes=1))
        async with AsyncSession(engine) as holder:
            await holder.execute(select(EventModel).where(EventModel.id == due).with_for_update())
            await _tick(engine, "events.emit_started")
            skipped = (await _row(engine, due)).started_emitted_at
            await holder.rollback()
        await _tick(engine, "events.emit_started")
        return skipped, (await _row(engine, due)).started_emitted_at

    skipped, emitted = _run(integration_session_maker, scenario)

    assert skipped is None
    assert emitted == TICK
