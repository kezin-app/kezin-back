"""The server-side `attend` counter with in-memory doubles (CAP-3; BRQ-14 R13, A11, AC14;
Q-ANALYTICS-1): participant records only, the Asia/Almaty start day, never below zero, and no
person in a use case, a row or a log line."""

import asyncio
import logging
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.contracts.attendances_events import (
    RECORD_CREATED,
    RECORD_CREATED_VERSION,
    RECORD_REMOVED,
    RECORD_REMOVED_VERSION,
)
from app.common.events.envelope import EventEnvelope
from app.modules.analytics.application.subscribers.attend import (
    COUNT_ATTEND_ON_RECORD_CREATED_SUBSCRIBER,
    COUNT_ATTEND_ON_RECORD_REMOVED_SUBSCRIBER,
    attend_subscribers,
)
from app.modules.analytics.application.use_cases.count_attend_on_record_created import (
    CountAttendOnRecordCreatedUseCase,
)
from app.modules.analytics.application.use_cases.count_attend_on_record_removed import (
    CountAttendOnRecordRemovedUseCase,
)
from app.modules.analytics.domain.entities import DailyCounterKey
from app.modules.analytics.domain.enums import CounterName
from app.modules.analytics.domain.exceptions import (
    AnalyticsEventFactsMissingError,
    AttendCounterNotYetVisibleError,
)
from tests.analytics.fakes import FakeDailyCounterRepository, FakeEventReader, make_event_facts

NOW = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)
START = datetime(2026, 12, 10, 20, 0, tzinfo=UTC)  # 01:00 on 11 December in Almaty


class World:
    def __init__(self) -> None:
        self.events = FakeEventReader()
        self.counters = FakeDailyCounterRepository()
        self.event = self.events.add(make_event_facts(start_at=START, type="private"))

    @property
    def key(self) -> DailyCounterKey:
        return DailyCounterKey(
            day=date(2026, 12, 11),
            name=CounterName.ATTEND,
            category_id=self.event.category_id,
            event_type="private",
        )

    def created(self, *, is_author: bool = False, event_id: UUID | None = None) -> bool:
        use_case = CountAttendOnRecordCreatedUseCase(self.counters, self.events, lambda: NOW)
        return asyncio.run(use_case.execute(event_id or self.event.event_id, is_author=is_author))

    def removed(self, *, is_author: bool = False, event_id: UUID | None = None) -> bool:
        use_case = CountAttendOnRecordRemovedUseCase(self.counters, self.events, lambda: NOW)
        return asyncio.run(use_case.execute(event_id or self.event.event_id, is_author=is_author))


def test_a_participant_record_adds_one_attend_on_the_almaty_day_of_the_start() -> None:
    world = World()

    assert world.created() is True
    assert world.created() is True

    assert world.counters.counts == {world.key: 2}
    assert world.counters.touched_at == [NOW, NOW]


def test_the_organizer_automatic_record_is_not_counted_and_reads_nothing() -> None:
    world = World()

    assert world.created(is_author=True) is False
    assert world.removed(is_author=True) is False

    assert world.counters.counts == {}
    assert world.events.reads == 0


def test_a_removed_participant_record_subtracts_one() -> None:
    world = World()
    world.created()
    world.created()

    assert world.removed() is True

    assert world.counters.counts == {world.key: 1}


def test_a_removal_with_nothing_to_subtract_fails_the_delivery_for_a_retry_and_warns_without_a_person(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The record's creation is delivered by another subscriber and may come later (D-ANL-3-2):
    the counter never goes below zero, and the retried removal finds the count once it exists."""
    world = World()
    caplog.set_level(logging.WARNING)

    with pytest.raises(AttendCounterNotYetVisibleError):
        world.removed()
    assert world.counters.counts == {}
    world.created()
    assert world.removed() is True

    assert world.counters.counts == {world.key: 0}
    [record] = [r for r in caplog.records if "analytics_attend_not_yet_counted" in r.getMessage()]
    assert record.levelno == logging.WARNING
    assert str(world.event.event_id) in record.getMessage()
    assert "2026-12-11" in record.getMessage()


def test_an_unknown_event_fails_the_delivery_and_changes_nothing() -> None:
    world = World()
    unknown = uuid4()

    with pytest.raises(AnalyticsEventFactsMissingError):
        world.created(event_id=unknown)
    with pytest.raises(AnalyticsEventFactsMissingError):
        world.removed(event_id=unknown)

    assert world.counters.counts == {}


def _envelope(name: str, version: int, payload: dict[str, Any]) -> EventEnvelope:
    return EventEnvelope(
        outbox_id=uuid4(),
        name=name,
        version=version,
        occurred_at=NOW,
        aggregate_type="event",
        aggregate_id=UUID(payload["event_id"]),
        aggregate_seq=1,
        payload=payload,
    )


def test_the_subscribers_listen_to_the_attendances_events_and_never_log_the_person(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = World()
    user_id = uuid4()
    created, removed = attend_subscribers(lambda _s: world.counters, lambda _s: world.events)
    assert (created.name, created.event_name, created.event_version) == (
        COUNT_ATTEND_ON_RECORD_CREATED_SUBSCRIBER,
        RECORD_CREATED,
        RECORD_CREATED_VERSION,
    )
    assert (removed.name, removed.event_name, removed.event_version) == (
        COUNT_ATTEND_ON_RECORD_REMOVED_SUBSCRIBER,
        RECORD_REMOVED,
        RECORD_REMOVED_VERSION,
    )
    common = {"record_id": str(uuid4()), "event_id": str(world.event.event_id)}
    caplog.set_level(logging.DEBUG)
    session: Any = object()

    async def scenario() -> None:
        for _ in range(2):
            await created.handle(
                _envelope(
                    RECORD_CREATED,
                    1,
                    {
                        **common,
                        "user_id": str(user_id),
                        "methods": ["check_off"],
                        "is_author": False,
                        "created_at": NOW.isoformat(),
                    },
                ),
                session,
            )
        await removed.handle(
            _envelope(
                RECORD_REMOVED,
                1,
                {
                    **common,
                    "user_id": str(user_id),
                    "is_author": False,
                    "actor_kind": "organizer",
                    "removed_at": NOW.isoformat(),
                },
            ),
            session,
        )

    asyncio.run(scenario())

    assert world.counters.counts == {world.key: 1}
    assert caplog.records
    assert all(str(user_id) not in record.getMessage() for record in caplog.records)
