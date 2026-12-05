"""`EvaluateRecordingUseCase` over in-memory doubles (CAP-7; BRQ-06 S4 step 1, R6, R8, R11, A9,
AC9; attendances.md §3, §7)."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from app.common.contracts.attendance_records import RecordingStatus
from app.common.contracts.event_facts import EventFacts
from app.modules.attendances.application.use_cases.evaluate_recording import (
    EvaluateRecordingUseCase,
)
from tests.attendances.fakes import (
    FakeEventReader,
    FakeMembershipReader,
    InMemoryEventStateRepository,
    InMemoryRecordRepository,
    RecordingOutbox,
    make_event_facts,
    make_record,
)

START = datetime(2027, 3, 1, 15, 0, tzinfo=UTC)
END = START + timedelta(hours=2)
DUE = END + timedelta(hours=24)


class _World:
    def __init__(self, event: EventFacts, now: datetime = DUE) -> None:
        self.event = event
        self.now = now
        self.states = InMemoryEventStateRepository()
        self.records = InMemoryRecordRepository()
        self.events = FakeEventReader(event)
        self.memberships = FakeMembershipReader()
        self.outbox = RecordingOutbox()
        asyncio.run(
            self.states.insert_if_absent(
                event_id=event.event_id,
                organizer_id=event.organizer_id,
                start_at=event.start_at,
                end_at=event.end_at,
                now=START - timedelta(days=3),
            )
        )

    @property
    def event_id(self) -> UUID:
        return self.event.event_id

    def run(self, scheduled_end_at: datetime | None = END) -> bool:
        use_case = EvaluateRecordingUseCase(
            self.states,
            self.records,
            self.events,
            self.memberships,
            self.outbox,
            lambda: self.now,
        )
        return asyncio.run(use_case.execute(self.event_id, scheduled_end_at))


def test_participant_records_make_the_event_recorded_with_the_confirmation_snapshot() -> None:
    world = _World(make_event_facts(start_at=START))
    asyncio.run(
        world.records.insert_author_record(
            event_id=world.event_id, organizer_id=world.event.organizer_id, now=START
        )
    )
    first, second = sorted([uuid4(), uuid4()])
    world.records.add(make_record(event_id=world.event_id, user_id=second))
    world.records.add(make_record(event_id=world.event_id, user_id=first))
    world.memberships.confirmations[world.event_id] = 5

    assert world.run() is True

    state = world.states.rows[world.event_id]
    assert (state.recording_status, state.confirmations_count, state.evaluated_at) == (
        RecordingStatus.RECORDED,
        5,
        DUE,
    )
    assert world.states.locked == [world.event_id]
    [event] = world.outbox.events
    assert (event.name, event.version, event.aggregate_id) == (
        "attendances.event.evaluated",
        1,
        world.event_id,
    )
    assert event.payload == {
        "event_id": world.event_id,
        "organizer_id": world.event.organizer_id,
        "start_at": START,
        "recording_status": "recorded",
        "participant_user_ids": [first, second],
        "confirmations_count": 5,
        "evaluated_at": DUE,
    }


def test_the_author_record_alone_leaves_the_event_not_recorded() -> None:
    world = _World(make_event_facts(start_at=START, state="completed"))
    asyncio.run(
        world.records.insert_author_record(
            event_id=world.event_id, organizer_id=world.event.organizer_id, now=START
        )
    )

    assert world.run() is True

    state = world.states.rows[world.event_id]
    assert (state.recording_status, state.confirmations_count) == (RecordingStatus.NOT_RECORDED, 0)
    assert world.outbox.events[0].payload["participant_user_ids"] == []
    assert world.outbox.events[0].payload["recording_status"] == "not_recorded"


def test_a_second_run_is_a_no_op() -> None:
    world = _World(make_event_facts(start_at=START))
    world.run()
    world.records.add(make_record(event_id=world.event_id, user_id=uuid4()))
    world.now = DUE + timedelta(minutes=5)

    assert world.run() is False
    assert world.run(None) is False
    assert len(world.outbox.events) == 1
    assert world.states.rows[world.event_id].recording_status == RecordingStatus.NOT_RECORDED


def test_a_moved_end_makes_the_old_run_a_no_op() -> None:
    event = make_event_facts(start_at=START)
    world = _World(event)
    world.events.add(replace(event, end_at=END + timedelta(hours=1)))

    assert world.run(END) is False
    assert world.outbox.events == []
    assert world.states.rows[world.event_id].evaluated_at is None


def test_cancelled_frozen_missing_or_early_events_are_never_evaluated() -> None:
    for state in ("hidden", "under_review", "cancelled", "draft"):
        world = _World(make_event_facts(start_at=START, state=state))
        assert world.run() is False, state

    world = _World(make_event_facts(start_at=START, cancelled_at=START))
    assert world.run() is False

    world = _World(make_event_facts(start_at=START))
    asyncio.run(world.states.set_cancelled(world.event_id, cancelled_at=START, now=START))
    assert world.run() is False
    assert world.states.rows[world.event_id].recording_status == RecordingStatus.PENDING

    world = _World(make_event_facts(start_at=START))
    world.events.events.clear()
    assert world.run() is False

    world = _World(make_event_facts(start_at=START), now=DUE - timedelta(seconds=1))
    assert world.run() is False
    assert world.run(None) is False

    world = _World(make_event_facts(start_at=START))
    world.states.rows.clear()
    assert world.run() is False
