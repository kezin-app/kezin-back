"""CAP-3 over PostgreSQL: the event state repository and the three lifecycle subscribers with
the real worker (BRQ-06 R2, R3, R11, A9, S4.1; AD-5, AD-16 T1, T4, T8). Events is the producer;
the platform test helper emits `_events.md` payloads and a double stands for `EventReader`, so
the fire times come from the reader and the payload carries different times on purpose."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.event_facts import EventFacts
from app.common.contracts.events_events import (
    EVENT_CANCELLED,
    EVENT_CANCELLED_VERSION,
    EVENT_CHANGED,
    EVENT_CHANGED_VERSION,
    EVENT_PUBLISHED,
    EVENT_PUBLISHED_VERSION,
)
from app.core.dependencies import build_event_registry, build_module_jobs
from app.core.outbox.store import OutboxStore
from app.modules.attendances.application.subscribers import event_lifecycle_subscribers
from app.modules.attendances.domain.entities import AttendanceEventState
from app.modules.attendances.infrastructure.persistence.sqlalchemy_event_state_repository import (
    SqlAlchemyAttendanceEventStateRepository,
)
from tests.attendances.fakes import FakeEventReader, make_event_facts
from tests.integration_helpers import run_db_operation
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC).replace(microsecond=0)


def _state(event_id: UUID) -> AttendanceEventState | None:
    async def read(session: AsyncSession) -> AttendanceEventState | None:
        return await SqlAlchemyAttendanceEventStateRepository(session).get(event_id)

    return run_db_operation(read)


def test_the_repository_inserts_once_locks_refreshes_times_and_cancels_once() -> None:
    event_id, organizer_id = uuid4(), uuid4()
    start = NOW + timedelta(days=2)

    async def scenario(session: AsyncSession) -> tuple[bool, bool, AttendanceEventState | None]:
        states = SqlAlchemyAttendanceEventStateRepository(session)
        first = await states.insert_if_absent(
            event_id=event_id,
            organizer_id=organizer_id,
            start_at=start,
            end_at=start + timedelta(hours=2),
            now=NOW,
        )
        second = await states.insert_if_absent(
            event_id=event_id,
            organizer_id=uuid4(),
            start_at=start + timedelta(days=9),
            end_at=start + timedelta(days=9, hours=2),
            now=NOW,
        )
        await states.set_times(
            event_id,
            start_at=start + timedelta(hours=1),
            end_at=start + timedelta(hours=5),
            now=NOW,
        )
        await states.set_cancelled(event_id, cancelled_at=NOW - timedelta(minutes=1), now=NOW)
        await states.set_cancelled(event_id, cancelled_at=NOW, now=NOW)
        locked = await states.get(event_id, for_update=True)
        await session.commit()
        return first, second, locked

    first, second, locked = run_db_operation(scenario)

    assert (first, second) == (True, False)
    assert locked is not None
    assert locked.organizer_id == organizer_id
    assert (locked.start_at, locked.end_at) == (
        start + timedelta(hours=1),
        start + timedelta(hours=5),
    )
    assert locked.cancelled_at == NOW - timedelta(minutes=1)
    assert locked.recording_status == "pending"
    assert locked.qr_key_version == 1
    assert (locked.confirmations_count, locked.author_record_created_at, locked.evaluated_at) == (
        None,
        None,
        None,
    )
    assert _state(uuid4()) is None


def _published_payload(event: EventFacts, *, is_resume: bool = False) -> dict[str, Any]:
    stale = event.start_at + timedelta(days=30)  # the payload copy is never used for fire times
    return {
        "event_id": event.event_id,
        "organizer_id": event.organizer_id,
        "type": event.type,
        "occurred_at": NOW,
        "title": event.title,
        "category_id": event.category_id,
        "city_id": event.city_id,
        "start_at": stale,
        "end_at": stale + timedelta(hours=2),
        "capacity": event.capacity,
        "published_at": NOW,
        "via": "restored" if is_resume else "direct",
        "is_resume": is_resume,
        "review_round": 0,
        "post_review_flagged": False,
    }


def _changed_payload(event: EventFacts) -> dict[str, Any]:
    times = {
        "start_at": event.start_at,
        "end_at": event.end_at,
        "location_text": event.location_text,
        "meeting_point_text": None,
    }
    return {
        "event_id": event.event_id,
        "organizer_id": event.organizer_id,
        "type": event.type,
        "occurred_at": NOW,
        "changed_fields": ["start_at", "end_at"],
        "old": times,
        "new": times,
        "schedule_or_place_changed": True,
        "capacity_old": event.capacity,
        "capacity_new": event.capacity,
        "joined_user_ids": [],
        "waitlisted_user_ids": [],
        "changed_at": NOW,
    }


def _cancelled_payload(event: EventFacts, cancelled_at: datetime) -> dict[str, Any]:
    return {
        "event_id": event.event_id,
        "organizer_id": event.organizer_id,
        "type": event.type,
        "occurred_at": cancelled_at,
        "previous_state": "published",
        "reason_code": "organizer_changed_plans",
        "reason_text": None,
        "cancelled_by": "organizer",
        "counted_in_reputation": False,
        "start_at": event.start_at,
        "joined_user_ids": [],
        "waitlisted_user_ids": [],
        "cancelled_at": cancelled_at,
    }


async def _deliver(
    settings: Any, reader: FakeEventReader, deliveries: list[tuple[str, int, dict[str, Any]]]
) -> tuple[list[Any], int]:
    """Emits each payload and runs the real worker until it is dispatched. The events of the
    test sit in the past, so the requested jobs run at once and the queue drains; the test
    asserts the requests, never job runs (epic 3 retro P5). The jobs here read the real
    `EventReader`, which does not know the double's events, so their runs are no-ops; the
    job outcomes are covered by `test_recording_jobs_integration.py`."""
    registry = build_event_registry()
    subscribers = event_lifecycle_subscribers(
        SqlAlchemyAttendanceEventStateRepository,
        lambda _session: reader,
        lambda session: OutboxStore(session, registry),
    )
    async with OutboxHarness(
        settings, events=registry, subscribers=subscribers, jobs=build_module_jobs()
    ) as harness:
        for name, version, payload in deliveries:
            await harness.emit(payload["event_id"], name=name, version=version, payload=payload)
            await harness.run_until_idle()
        event_id = str(deliveries[0][2]["event_id"])
        requests = await harness.rows(
            """
            SELECT name, schedule_at, queueing_lock FROM outbox_events
            WHERE name LIKE 'job:attendances.%' AND payload->>'event_id' = :event_id
            ORDER BY aggregate_seq, name
            """,
            event_id=event_id,
        )
        dead = int(
            await harness.scalar(
                "SELECT count(*) FROM outbox_dead_letters WHERE subscriber LIKE 'attendances.%'"
                " OR name LIKE 'job:attendances.%'"
            )
        )
        return requests, dead


def _past_event() -> EventFacts:
    return make_event_facts(start_at=NOW - timedelta(days=3))


def test_published_then_changed_then_cancelled_follow_the_reader(integration_settings: Any) -> None:
    event = _past_event()
    reader = FakeEventReader(event)
    moved = make_event_facts(
        event_id=event.event_id,
        organizer_id=event.organizer_id,
        start_at=event.start_at + timedelta(hours=3),
    )
    cancelled_at = NOW - timedelta(hours=1)

    requests, dead = asyncio.run(
        _deliver(
            integration_settings,
            reader,
            [(EVENT_PUBLISHED, EVENT_PUBLISHED_VERSION, _published_payload(event))],
        )
    )
    assert dead == 0
    state = _state(event.event_id)
    assert state is not None
    assert (state.organizer_id, state.start_at, state.end_at, state.cancelled_at) == (
        event.organizer_id,
        event.start_at,
        event.end_at,
        None,
    )
    start, end = event.start_at.isoformat(), event.end_at.isoformat()
    assert {(r.name, r.schedule_at, r.queueing_lock) for r in requests} == {
        (
            "job:attendances.create_author_record",
            event.start_at,
            f"attendances.create_author_record:{event.event_id}:{start}",
        ),
        (
            "job:attendances.evaluate_recording",
            event.end_at + timedelta(hours=24),
            f"attendances.evaluate_recording:{event.event_id}:{end}",
        ),
    }

    reader.add(moved)
    requests, dead = asyncio.run(
        _deliver(
            integration_settings,
            reader,
            [
                (EVENT_CHANGED, EVENT_CHANGED_VERSION, _changed_payload(event)),
                (EVENT_CANCELLED, EVENT_CANCELLED_VERSION, _cancelled_payload(event, cancelled_at)),
            ],
        )
    )
    assert dead == 0
    state = _state(event.event_id)
    assert state is not None
    assert (state.start_at, state.end_at, state.cancelled_at) == (
        moved.start_at,
        moved.end_at,
        cancelled_at,
    )
    assert {r.schedule_at for r in requests} == {
        event.start_at,
        event.end_at + timedelta(hours=24),
        moved.start_at,
        moved.end_at + timedelta(hours=24),
    }


def test_a_resume_adds_no_second_state_and_keeps_the_cancellation(
    integration_settings: Any,
) -> None:
    event = _past_event()
    reader = FakeEventReader(event)
    cancelled_at = NOW - timedelta(hours=2)

    requests, dead = asyncio.run(
        _deliver(
            integration_settings,
            reader,
            [
                (EVENT_PUBLISHED, EVENT_PUBLISHED_VERSION, _published_payload(event)),
                (
                    EVENT_PUBLISHED,
                    EVENT_PUBLISHED_VERSION,
                    _published_payload(event, is_resume=True),
                ),
                (EVENT_CANCELLED, EVENT_CANCELLED_VERSION, _cancelled_payload(event, cancelled_at)),
                (
                    EVENT_PUBLISHED,
                    EVENT_PUBLISHED_VERSION,
                    _published_payload(event, is_resume=True),
                ),
            ],
        )
    )

    assert dead == 0
    state = _state(event.event_id)
    assert state is not None
    assert (state.start_at, state.cancelled_at) == (event.start_at, cancelled_at)
    assert len(requests) == 4  # first publication and the resume; none after the cancellation
    assert len({r.queueing_lock for r in requests}) == 2


def test_events_under_first_review_get_no_state(integration_settings: Any) -> None:
    event = make_event_facts(
        start_at=NOW - timedelta(days=3), state="under_review", ever_published=False
    )

    requests, dead = asyncio.run(
        _deliver(
            integration_settings,
            FakeEventReader(event),
            [
                (EVENT_CHANGED, EVENT_CHANGED_VERSION, _changed_payload(event)),
                (EVENT_CANCELLED, EVENT_CANCELLED_VERSION, _cancelled_payload(event, NOW)),
            ],
        )
    )

    assert (requests, dead) == ([], 0)
    assert _state(event.event_id) is None
