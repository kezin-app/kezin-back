"""CAP-7 over PostgreSQL: the repository methods the jobs rely on (epic 3 retro P2), the two timed
jobs through the real worker, and the sweep (BRQ-06 S4 step 1, R6, R8, R11, A9, AC9;
attendances.md §7). Events and participations are stood in for by doubles of `EventReader` and
`EventMembershipReader`; the worker tests assert rows and outbox rows, never job-run counts
(epic 3 retro P5)."""

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.attendance_records import RecordingStatus
from app.common.contracts.event_facts import EventFacts
from app.common.events.jobs import JobDefinition
from app.core.dependencies import build_event_registry
from app.core.outbox.store import OutboxStore
from app.modules.attendances.application.jobs import (
    create_author_record_job,
    evaluate_recording_job,
    sweep_job,
)
from app.modules.attendances.application.operations.request_lifecycle_jobs_operation import (
    request_lifecycle_jobs,
)
from app.modules.attendances.domain.entities import AttendanceEventState, CorrectionLogEntry
from app.modules.attendances.domain.enums import (
    AttendanceMethod,
    CorrectionAction,
    CorrectionActorKind,
)
from app.modules.attendances.infrastructure.persistence.sqlalchemy_attendance_record_repository import (  # noqa: E501
    SqlAlchemyAttendanceRecordRepository,
)
from app.modules.attendances.infrastructure.persistence.sqlalchemy_event_state_repository import (
    SqlAlchemyAttendanceEventStateRepository,
)
from app.modules.attendances.infrastructure.persistence.sqlalchemy_models import (
    AttendanceCorrectionLogModel,
    AttendanceRecordModel,
)
from tests.attendances.fakes import FakeEventMembershipReader, FakeEventReader, make_event_facts
from tests.integration_helpers import run_db_operation
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC).replace(microsecond=0)
# Sweep tests tick far in the future, so only their own rows fall inside the sweep window.
FUTURE = datetime(2031, 6, 1, 12, 0, tzinfo=UTC) + timedelta(minutes=uuid4().int % 100_000)


def _state(event_id: UUID) -> AttendanceEventState | None:
    async def read(session: AsyncSession) -> AttendanceEventState | None:
        return await SqlAlchemyAttendanceEventStateRepository(session).get(event_id)

    return run_db_operation(read)


def _records(event_id: UUID) -> list[AttendanceRecordModel]:
    async def read(session: AsyncSession) -> list[AttendanceRecordModel]:
        rows = await session.scalars(
            select(AttendanceRecordModel).where(AttendanceRecordModel.event_id == event_id)
        )
        return list(rows)

    return run_db_operation(read)


def _insert_state(event: EventFacts) -> None:
    async def write(session: AsyncSession) -> None:
        await SqlAlchemyAttendanceEventStateRepository(session).insert_if_absent(
            event_id=event.event_id,
            organizer_id=event.organizer_id,
            start_at=event.start_at,
            end_at=event.end_at,
            now=event.start_at - timedelta(days=3),
        )
        await session.commit()

    run_db_operation(write)


def _insert_participant(event_id: UUID, user_id: UUID) -> None:
    async def write(session: AsyncSession) -> None:
        session.add(
            AttendanceRecordModel(
                id=uuid4(),
                event_id=event_id,
                user_id=user_id,
                is_author=False,
                methods=[AttendanceMethod.QR.value],
                created_by=user_id,
            )
        )
        await session.commit()

    run_db_operation(write)


def test_the_repositories_mark_once_list_due_rows_and_write_records() -> None:
    event = make_event_facts(start_at=FUTURE - timedelta(days=1))
    later = make_event_facts(start_at=FUTURE - timedelta(hours=3))
    cancelled = make_event_facts(start_at=FUTURE - timedelta(days=1, hours=1))
    for item in (event, later, cancelled):
        _insert_state(item)
    participant, removed = uuid4(), uuid4()
    _insert_participant(event.event_id, participant)
    _insert_participant(event.event_id, removed)

    async def scenario(session: AsyncSession) -> dict[str, Any]:
        states = SqlAlchemyAttendanceEventStateRepository(session)
        records = SqlAlchemyAttendanceRecordRepository(session)
        await states.set_cancelled(cancelled.event_id, cancelled_at=FUTURE, now=FUTURE)
        await session.execute(
            update(AttendanceRecordModel)
            .where(AttendanceRecordModel.user_id == removed)
            .values(removed_at=FUTURE)
        )
        window_from = FUTURE - timedelta(days=7)
        author_due = await states.list_author_record_due(
            start_from=window_from, start_to=FUTURE, limit=10
        )
        author_due_limited = await states.list_author_record_due(
            start_from=window_from, start_to=FUTURE, limit=1
        )
        evaluation_due = await states.list_evaluation_due(
            end_from=FUTURE - timedelta(days=7), end_to=FUTURE, limit=10
        )
        record_id = await records.insert_author_record(
            event_id=event.event_id, organizer_id=event.organizer_id, now=FUTURE
        )
        again = await records.insert_author_record(
            event_id=event.event_id, organizer_id=event.organizer_id, now=FUTURE
        )
        assert record_id is not None
        await records.add_correction_log(
            CorrectionLogEntry(
                record_id=record_id,
                event_id=event.event_id,
                user_id=event.organizer_id,
                actor_id=event.organizer_id,
                actor_kind=CorrectionActorKind.SYSTEM,
                action=CorrectionAction.ADD,
                method=AttendanceMethod.AUTHOR,
                created_at=FUTURE,
            )
        )
        participants = await records.list_participant_user_ids(event.event_id)
        await states.mark_author_record_created(event.event_id, now=FUTURE)
        await states.mark_author_record_created(event.event_id, now=FUTURE + timedelta(hours=1))
        await states.mark_evaluated(
            event.event_id,
            recording_status=RecordingStatus.RECORDED,
            confirmations_count=4,
            now=FUTURE,
        )
        await states.mark_evaluated(
            event.event_id,
            recording_status=RecordingStatus.NOT_RECORDED,
            confirmations_count=9,
            now=FUTURE + timedelta(hours=1),
        )
        after_author = await states.list_author_record_due(
            start_from=window_from, start_to=FUTURE, limit=10
        )
        after_evaluation = await states.list_evaluation_due(
            end_from=FUTURE - timedelta(days=7), end_to=FUTURE, limit=10
        )
        logs = list(
            await session.scalars(
                select(AttendanceCorrectionLogModel).where(
                    AttendanceCorrectionLogModel.event_id == event.event_id
                )
            )
        )
        await session.commit()
        return {
            "author_due": author_due,
            "author_due_limited": author_due_limited,
            "evaluation_due": evaluation_due,
            "record_id": record_id,
            "again": again,
            "participants": participants,
            "after_author": after_author,
            "after_evaluation": after_evaluation,
            "logs": logs,
        }

    result = run_db_operation(scenario)

    assert result["author_due"] == [event.event_id, later.event_id]
    assert result["author_due_limited"] == [event.event_id]
    assert result["evaluation_due"] == [event.event_id, later.event_id]
    assert result["again"] is None
    assert result["participants"] == [participant]
    assert result["after_author"] == [later.event_id]
    assert result["after_evaluation"] == [later.event_id]
    [log] = result["logs"]
    assert (log.record_id, log.actor_kind, log.action, log.method, log.reason) == (
        result["record_id"],
        "system",
        "add",
        "author",
        None,
    )
    author = next(r for r in _records(event.event_id) if r.is_author)
    assert (author.id, author.user_id, author.methods, author.created_by) == (
        result["record_id"],
        event.organizer_id,
        ["author"],
        event.organizer_id,
    )
    state = _state(event.event_id)
    assert state is not None
    assert (
        state.author_record_created_at,
        state.evaluated_at,
        state.recording_status,
        state.confirmations_count,
    ) == (FUTURE, FUTURE, RecordingStatus.RECORDED, 4)


def _jobs(reader: FakeEventReader, memberships: FakeEventMembershipReader) -> list[JobDefinition]:
    registry = build_event_registry()
    deps: dict[str, Any] = {
        "states_for": SqlAlchemyAttendanceEventStateRepository,
        "records_for": SqlAlchemyAttendanceRecordRepository,
        "events_for": lambda _session: reader,
        "outbox_for": lambda session: OutboxStore(session, registry),
    }
    return [
        create_author_record_job(**deps),
        evaluate_recording_job(**deps, memberships_for=lambda _session: memberships),
        sweep_job(**deps, memberships_for=lambda _session: memberships),
    ]


async def _run_requests(
    settings: Any,
    reader: FakeEventReader,
    memberships: FakeEventMembershipReader,
    requests: Sequence[tuple[UUID, datetime, datetime]],
) -> tuple[list[Any], int]:
    """Requests the two timed jobs for each (event, start, end) the way the lifecycle subscribers
    do and runs the real worker until the queue drains. Returns the module's outbox events of
    the first event and the dead-letter count."""
    registry = build_event_registry()
    async with OutboxHarness(settings, events=registry, jobs=_jobs(reader, memberships)) as harness:
        for event_id, start_at, end_at in requests:
            async with harness.session_maker() as session:
                await request_lifecycle_jobs(
                    OutboxStore(session, registry), event_id, start_at=start_at, end_at=end_at
                )
                await session.commit()
        await harness.run_until_idle()
        events = await harness.rows(
            """
            SELECT name, payload FROM outbox_events
            WHERE name LIKE 'attendances.%' AND aggregate_id = :event_id
            ORDER BY aggregate_seq
            """,
            event_id=requests[0][0],
        )
        dead = int(
            await harness.scalar(
                "SELECT count(*) FROM outbox_dead_letters WHERE name LIKE 'job:attendances.%'"
            )
        )
        return events, dead


def test_the_worker_creates_the_author_record_and_evaluates_the_event(
    integration_settings: Any,
) -> None:
    event = make_event_facts(start_at=NOW - timedelta(days=3))
    reader, memberships = FakeEventReader(event), FakeEventMembershipReader()
    memberships.confirmations[event.event_id] = 3
    participant = uuid4()
    _insert_state(event)
    _insert_participant(event.event_id, participant)

    events, dead = asyncio.run(
        _run_requests(
            integration_settings,
            reader,
            memberships,
            [(event.event_id, event.start_at, event.end_at)],
        )
    )

    assert dead == 0
    state = _state(event.event_id)
    assert state is not None
    assert state.author_record_created_at is not None
    assert (state.recording_status, state.confirmations_count) == (RecordingStatus.RECORDED, 3)
    assert state.evaluated_at is not None
    author = next(r for r in _records(event.event_id) if r.is_author)
    names = [row.name for row in events]
    assert names.count("attendances.record.created") == 1
    assert names.count("attendances.event.evaluated") == 1
    created = next(r.payload for r in events if r.name == "attendances.record.created")
    assert (created["record_id"], created["methods"], created["is_author"]) == (
        str(author.id),
        ["author"],
        True,
    )
    evaluated = next(r.payload for r in events if r.name == "attendances.event.evaluated")
    assert evaluated["recording_status"] == "recorded"
    assert evaluated["participant_user_ids"] == [str(participant)]
    assert evaluated["confirmations_count"] == 3
    assert evaluated["organizer_id"] == str(event.organizer_id)


def test_a_moved_start_makes_the_old_jobs_no_ops(integration_settings: Any) -> None:
    old = make_event_facts(start_at=NOW - timedelta(days=3))
    moved = replace(
        old, start_at=old.start_at + timedelta(hours=3), end_at=old.end_at + timedelta(hours=3)
    )
    reader, memberships = FakeEventReader(moved), FakeEventMembershipReader()
    _insert_state(old)

    events, dead = asyncio.run(
        _run_requests(
            integration_settings, reader, memberships, [(old.event_id, old.start_at, old.end_at)]
        )
    )

    assert (events, dead) == ([], 0)
    state = _state(old.event_id)
    assert state is not None
    assert (state.author_record_created_at, state.evaluated_at) == (None, None)
    assert state.recording_status == RecordingStatus.PENDING
    assert _records(old.event_id) == []


def test_a_cancelled_event_is_never_recorded_or_evaluated(integration_settings: Any) -> None:
    event = make_event_facts(start_at=NOW - timedelta(days=3))
    reader, memberships = FakeEventReader(event), FakeEventMembershipReader()
    _insert_state(event)

    async def cancel(session: AsyncSession) -> None:
        await SqlAlchemyAttendanceEventStateRepository(session).set_cancelled(
            event.event_id, cancelled_at=event.start_at - timedelta(hours=1), now=NOW
        )
        await session.commit()

    run_db_operation(cancel)

    events, dead = asyncio.run(
        _run_requests(
            integration_settings,
            reader,
            memberships,
            [(event.event_id, event.start_at, event.end_at)],
        )
    )

    assert (events, dead) == ([], 0)
    state = _state(event.event_id)
    assert state is not None
    assert (state.author_record_created_at, state.evaluated_at) == (None, None)
    assert _records(event.event_id) == []


def test_the_sweep_repairs_missed_runs_and_skips_frozen_and_recent_events() -> None:
    missed = make_event_facts(start_at=FUTURE - timedelta(days=2))
    started = make_event_facts(start_at=FUTURE - timedelta(hours=1))
    hidden = make_event_facts(start_at=FUTURE - timedelta(days=2), state="hidden")
    completed = make_event_facts(start_at=FUTURE - timedelta(days=3), state="completed")
    reader = FakeEventReader(missed, started, hidden, completed)
    memberships = FakeEventMembershipReader()
    memberships.confirmations[missed.event_id] = 2
    for event in (missed, started, hidden, completed):
        _insert_state(event)
    sweep = _jobs(reader, memberships)[2]

    async def tick(session: AsyncSession) -> None:
        await sweep.handler(session, {"timestamp": int(FUTURE.timestamp())})

    run_db_operation(tick)
    run_db_operation(tick)  # a second tick changes nothing

    state = _state(missed.event_id)
    assert state is not None
    assert state.author_record_created_at == FUTURE
    assert (state.recording_status, state.confirmations_count, state.evaluated_at) == (
        RecordingStatus.NOT_RECORDED,
        2,
        FUTURE,
    )
    assert [r.is_author for r in _records(missed.event_id)] == [True]

    state = _state(started.event_id)
    assert state is not None
    assert (state.author_record_created_at, state.evaluated_at) == (FUTURE, None)

    state = _state(hidden.event_id)
    assert state is not None
    assert (state.author_record_created_at, state.evaluated_at) == (None, None)
    assert _records(hidden.event_id) == []

    # A completed event is evaluated, but a missed author record is not created after the
    # fact: the contract requires the event to be published (attendances.md §7).
    state = _state(completed.event_id)
    assert state is not None
    assert (state.author_record_created_at, state.evaluated_at) == (None, FUTURE)
    assert state.recording_status == RecordingStatus.NOT_RECORDED
    assert _records(completed.event_id) == []
