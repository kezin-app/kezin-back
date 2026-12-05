"""`CreateAuthorRecordUseCase` over in-memory doubles (CAP-7; BRQ-06 R11; attendances.md §7)."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.common.contracts.event_facts import EventFacts
from app.modules.attendances.application.use_cases.create_author_record import (
    CreateAuthorRecordUseCase,
)
from app.modules.attendances.domain.enums import (
    AttendanceMethod,
    CorrectionAction,
    CorrectionActorKind,
)
from tests.attendances.fakes import (
    FakeEventReader,
    InMemoryEventStateRepository,
    InMemoryRecordRepository,
    RecordingOutbox,
    make_event_facts,
    make_record,
)

START = datetime(2027, 3, 1, 15, 0, tzinfo=UTC)


def _active(world: _World) -> set[tuple[UUID, UUID, bool]]:
    return {
        (r.event_id, r.user_id, r.is_author) for r in world.records.records if r.removed_at is None
    }


class _World:
    def __init__(self, event: EventFacts, now: datetime = START) -> None:
        self.event = event
        self.now = now
        self.states = InMemoryEventStateRepository()
        self.records = InMemoryRecordRepository()
        self.events = FakeEventReader(event)
        self.outbox = RecordingOutbox()
        asyncio.run(
            self.states.insert_if_absent(
                event_id=event.event_id,
                organizer_id=event.organizer_id,
                start_at=event.start_at,
                end_at=event.end_at,
                now=now - timedelta(days=3),
            )
        )

    def run(self, scheduled_start_at: datetime | None = START) -> bool:
        use_case = CreateAuthorRecordUseCase(
            self.states, self.records, self.events, self.outbox, lambda: self.now
        )
        return asyncio.run(use_case.execute(self.event.event_id, scheduled_start_at))

    @property
    def event_id(self) -> UUID:
        return self.event.event_id


def test_at_start_the_organizer_gets_one_author_record_logged_and_emitted() -> None:
    world = _World(make_event_facts(start_at=START))

    assert world.run() is True

    organizer = world.event.organizer_id
    assert _active(world) == {(world.event_id, organizer, True)}
    state = world.states.rows[world.event_id]
    assert state.author_record_created_at == START
    assert world.states.locked == [world.event_id]
    [log] = world.records.logs
    assert (log.user_id, log.actor_id, log.actor_kind, log.action, log.method, log.reason) == (
        organizer,
        organizer,
        CorrectionActorKind.SYSTEM,
        CorrectionAction.ADD,
        AttendanceMethod.AUTHOR,
        None,
    )
    [event] = world.outbox.events
    assert event.name == "attendances.record.created"
    assert event.aggregate_id == world.event_id
    assert event.payload == {
        "record_id": log.record_id,
        "event_id": world.event_id,
        "user_id": organizer,
        "methods": ["author"],
        "is_author": True,
        "created_at": START,
    }


def test_a_second_run_is_a_no_op() -> None:
    world = _World(make_event_facts(start_at=START))
    world.run()
    world.now = START + timedelta(minutes=5)

    assert world.run() is False
    assert world.run(None) is False
    assert len(world.outbox.events) == 1
    assert world.states.rows[world.event_id].author_record_created_at == START


def test_a_moved_start_makes_the_old_run_a_no_op() -> None:
    event = make_event_facts(start_at=START)
    world = _World(event)
    world.events.add(replace(event, start_at=START + timedelta(hours=2)))

    assert world.run(START) is False
    assert _active(world) == set()
    assert world.states.rows[world.event_id].author_record_created_at is None


def test_frozen_cancelled_or_missing_events_get_no_record() -> None:
    for state in ("hidden", "under_review", "cancelled", "completed", "draft"):
        world = _World(make_event_facts(start_at=START, state=state))
        assert world.run() is False, state
        assert _active(world) == set()

    world = _World(make_event_facts(start_at=START, cancelled_at=START - timedelta(hours=1)))
    assert world.run() is False

    world = _World(make_event_facts(start_at=START))
    asyncio.run(world.states.set_cancelled(world.event_id, cancelled_at=START, now=START))
    assert world.run() is False
    assert world.events.reads == 0  # the cancelled row stops the run before the reader

    world = _World(make_event_facts(start_at=START))
    world.events.events.clear()
    assert world.run() is False
    assert world.states.rows[world.event_id].author_record_created_at is None


def test_no_state_row_or_a_start_not_reached_is_a_no_op() -> None:
    world = _World(make_event_facts(start_at=START), now=START - timedelta(seconds=1))
    assert world.run() is False
    assert world.run(None) is False

    world = _World(make_event_facts(start_at=START))
    world.states.rows.clear()
    assert world.run() is False


def test_an_existing_organizer_record_is_kept_and_only_the_marker_is_set() -> None:
    world = _World(make_event_facts(start_at=START))
    world.records.add(
        make_record(event_id=world.event_id, user_id=world.event.organizer_id, is_author=True)
    )

    assert world.run() is True
    assert (world.records.logs, world.outbox.events) == ([], [])
    assert world.states.rows[world.event_id].author_record_created_at == START


def test_the_sweep_form_uses_the_current_start() -> None:
    event = make_event_facts(start_at=START - timedelta(hours=1))
    world = _World(event)

    assert world.run(None) is True
    assert _active(world) == {(world.event_id, event.organizer_id, True)}
