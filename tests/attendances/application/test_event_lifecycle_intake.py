"""The three event lifecycle use cases over in-memory doubles (CAP-3; BRQ-06 R2, R3, R11, A9,
S4.1; AD-16 T1, T4, T8)."""

import asyncio
from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID, uuid4

from app.common.contracts.attendance_records import RecordingStatus
from app.core.dependencies import build_module_jobs, build_subscribers
from app.modules.attendances.application.use_cases.cancel_on_event_cancelled import (
    CancelOnEventCancelledUseCase,
)
from app.modules.attendances.application.use_cases.refresh_state_on_changed import (
    RefreshStateOnChangedUseCase,
)
from app.modules.attendances.application.use_cases.upsert_state_on_published import (
    UpsertStateOnPublishedUseCase,
)
from tests.attendances.fakes import (
    FakeEventReader,
    InMemoryEventStateRepository,
    RecordingOutbox,
    make_event_facts,
)

NOW = datetime(2027, 2, 20, 9, 0, tzinfo=UTC)


def _clock() -> datetime:
    return NOW


class _World:
    def __init__(self, *events: object) -> None:
        self.states = InMemoryEventStateRepository()
        self.events = FakeEventReader(*events)  # type: ignore[arg-type]
        self.outbox = RecordingOutbox()

    def publish(self, event_id: UUID) -> bool:
        use_case = UpsertStateOnPublishedUseCase(self.states, self.events, self.outbox, _clock)
        return asyncio.run(use_case.execute(event_id))

    def change(self, event_id: UUID) -> bool:
        use_case = RefreshStateOnChangedUseCase(self.states, self.events, self.outbox, _clock)
        return asyncio.run(use_case.execute(event_id))

    def cancel(self, event_id: UUID, cancelled_at: datetime) -> bool:
        use_case = CancelOnEventCancelledUseCase(self.states, self.events, _clock)
        return asyncio.run(use_case.execute(event_id, cancelled_at))

    def locks(self) -> list[str | None]:
        return [request.queueing_lock for request in self.outbox.requests]

    def schedules(self) -> list[datetime | None]:
        return [request.schedule_at for request in self.outbox.requests]


def test_published_creates_a_pending_state_under_the_lock_and_requests_both_jobs() -> None:
    event = make_event_facts()
    world = _World(event)

    assert world.publish(event.event_id) is True

    state = world.states.rows[event.event_id]
    assert (state.organizer_id, state.start_at, state.end_at) == (
        event.organizer_id,
        event.start_at,
        event.end_at,
    )
    assert state.recording_status is RecordingStatus.PENDING
    assert world.states.locked == [event.event_id]
    author, evaluation = world.outbox.requests
    start, end = event.start_at.isoformat(), event.end_at.isoformat()
    assert author.job_name == "attendances.create_author_record"
    assert author.schedule_at == event.start_at
    assert author.args == {"event_id": str(event.event_id), "start_at": start}
    assert author.queueing_lock == f"attendances.create_author_record:{event.event_id}:{start}"
    assert evaluation.job_name == "attendances.evaluate_recording"
    assert evaluation.schedule_at == event.end_at + timedelta(hours=24)
    assert evaluation.args == {"event_id": str(event.event_id), "end_at": end}
    assert evaluation.queueing_lock == f"attendances.evaluate_recording:{event.event_id}:{end}"


def test_an_offset_time_gives_the_same_schedule_and_lock_text_as_utc() -> None:
    almaty = timezone(timedelta(hours=5))
    utc_event = make_event_facts()
    offset_event = make_event_facts(start_at=utc_event.start_at.astimezone(almaty))
    utc_world, offset_world = _World(utc_event), _World(offset_event)

    utc_world.publish(utc_event.event_id)
    offset_world.publish(offset_event.event_id)

    assert offset_world.schedules() == utc_world.schedules()
    assert [lock.replace(str(offset_event.event_id), "") for lock in offset_world.locks()] == [  # type: ignore[union-attr]
        lock.replace(str(utc_event.event_id), "")  # type: ignore[union-attr]
        for lock in utc_world.locks()
    ]
    assert all(lock.endswith("+00:00") for lock in offset_world.locks())  # type: ignore[union-attr]


def test_a_resume_keeps_the_state_and_repeats_the_same_requests() -> None:
    event = make_event_facts()
    world = _World(event)
    world.publish(event.event_id)
    created = world.states.rows[event.event_id]

    assert world.publish(event.event_id) is True

    assert world.states.rows == {event.event_id: created}
    assert world.locks()[:2] == world.locks()[2:]


def test_published_uses_the_times_read_again_under_the_lock() -> None:
    event = make_event_facts()
    moved = make_event_facts(
        event_id=event.event_id,
        organizer_id=event.organizer_id,
        start_at=event.start_at + timedelta(days=1),
    )
    world = _World(event)
    world.events.after_first_read = moved

    world.publish(event.event_id)

    assert world.states.rows[event.event_id].start_at == moved.start_at
    assert world.schedules() == [moved.start_at, moved.end_at + timedelta(hours=24)]


def test_published_for_a_missing_event_writes_nothing() -> None:
    world = _World()

    assert world.publish(uuid4()) is False
    assert world.states.rows == {} and world.outbox.requests == []


def test_published_after_the_cancellation_stores_it_and_requests_no_job() -> None:
    cancelled_at = NOW - timedelta(minutes=5)
    event = make_event_facts(state="cancelled", cancelled_at=cancelled_at)
    world = _World(event)

    assert world.publish(event.event_id) is False
    assert world.states.rows[event.event_id].cancelled_at == cancelled_at
    assert world.outbox.requests == []


def test_published_of_a_cancelled_state_changes_nothing() -> None:
    event = make_event_facts()
    world = _World(event)
    world.publish(event.event_id)
    world.cancel(event.event_id, NOW)
    world.outbox.requests.clear()
    world.events.add(
        make_event_facts(event_id=event.event_id, start_at=event.start_at + timedelta(days=1))
    )

    assert world.publish(event.event_id) is False
    assert world.states.rows[event.event_id].start_at == event.start_at
    assert world.outbox.requests == []


def test_changed_times_are_refreshed_from_the_reader_and_both_jobs_requested_again() -> None:
    event = make_event_facts()
    world = _World(event)
    world.publish(event.event_id)
    world.outbox.requests.clear()
    world.states.locked.clear()
    moved = world.events.add(
        make_event_facts(
            event_id=event.event_id,
            organizer_id=event.organizer_id,
            start_at=event.start_at + timedelta(hours=3),
            duration=timedelta(hours=4),
        )
    )

    assert world.change(event.event_id) is True

    state = world.states.rows[event.event_id]
    assert (state.start_at, state.end_at, state.updated_at) == (moved.start_at, moved.end_at, NOW)
    assert world.states.locked == [event.event_id]
    assert world.schedules() == [moved.start_at, moved.end_at + timedelta(hours=24)]


def test_changed_without_new_times_requests_nothing() -> None:
    event = make_event_facts()
    world = _World(event)
    world.publish(event.event_id)
    world.outbox.requests.clear()

    assert world.change(event.event_id) is False
    assert world.outbox.requests == []


def test_changed_before_the_published_delivery_creates_the_state_and_requests_both_jobs() -> None:
    event = make_event_facts()
    world = _World(event)

    assert world.change(event.event_id) is True

    assert world.states.rows[event.event_id].start_at == event.start_at
    assert world.schedules() == [event.start_at, event.end_at + timedelta(hours=24)]


def test_changed_or_cancelled_under_first_review_write_nothing() -> None:
    event = make_event_facts(state="under_review", ever_published=False)
    world = _World(event)

    assert world.change(event.event_id) is False
    assert world.cancel(event.event_id, NOW) is False
    assert world.states.rows == {} and world.outbox.requests == []


def test_changed_of_an_event_the_reader_shows_cancelled_stores_it_and_requests_nothing() -> None:
    event = make_event_facts()
    world = _World(event)
    world.publish(event.event_id)
    world.outbox.requests.clear()
    world.events.add(
        make_event_facts(
            event_id=event.event_id,
            start_at=event.start_at + timedelta(days=1),
            state="cancelled",
            cancelled_at=NOW,
        )
    )

    assert world.change(event.event_id) is False
    state = world.states.rows[event.event_id]
    assert (state.start_at, state.cancelled_at) == (event.start_at, NOW)
    assert world.outbox.requests == []


def test_changed_of_a_cancelled_state_writes_nothing() -> None:
    event = make_event_facts()
    world = _World(event)
    world.publish(event.event_id)
    world.cancel(event.event_id, NOW)
    world.outbox.requests.clear()
    world.events.add(
        make_event_facts(event_id=event.event_id, start_at=event.start_at + timedelta(days=1))
    )

    assert world.change(event.event_id) is False
    assert world.states.rows[event.event_id].start_at == event.start_at
    assert world.outbox.requests == []


def test_cancelled_sets_cancelled_at_once_under_the_lock() -> None:
    event = make_event_facts()
    world = _World(event)
    world.publish(event.event_id)
    world.states.locked.clear()
    first = NOW - timedelta(hours=1)

    assert world.cancel(event.event_id, first) is True
    assert world.cancel(event.event_id, NOW) is False

    assert world.states.rows[event.event_id].cancelled_at == first
    assert world.states.locked == [event.event_id, event.event_id]


def test_cancelled_before_the_published_delivery_creates_a_cancelled_state() -> None:
    event = make_event_facts()
    world = _World(event)

    assert world.cancel(event.event_id, NOW) is True
    assert world.publish(event.event_id) is False

    assert world.states.rows[event.event_id].cancelled_at == NOW
    assert world.outbox.requests == []


def test_cancelled_of_a_missing_event_writes_nothing() -> None:
    world = _World()

    assert world.cancel(uuid4(), NOW) is False
    assert world.states.rows == {}


def test_the_composition_root_registers_the_subscribers_and_the_jobs() -> None:
    names = {subscriber.name for subscriber in build_subscribers()}
    jobs = {job.name for job in build_module_jobs()}

    assert {
        "attendances.upsert_state_on_published",
        "attendances.refresh_state_on_changed",
        "attendances.cancel_on_event_cancelled",
    } <= names
    assert {"attendances.create_author_record", "attendances.evaluate_recording"} <= jobs
