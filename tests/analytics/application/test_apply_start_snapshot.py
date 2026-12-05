import asyncio
from uuid import UUID, uuid4

import pytest

from app.modules.analytics.application.use_cases.apply_start_snapshot import (
    ApplyStartSnapshotUseCase,
)
from app.modules.analytics.domain.enums import EventType, MetricRecordingStatus
from app.modules.analytics.domain.exceptions import EventFactsMissingError
from tests.analytics.fakes import (
    NOW,
    START_AT,
    WEEK,
    FakeEventReader,
    InMemoryEventMetricRepository,
    InMemoryWeeklyMetricRepository,
    make_event_facts,
    make_event_metric,
)


def _run(use_case: ApplyStartSnapshotUseCase, event_id: UUID, going: int, capacity: int) -> None:
    asyncio.run(use_case.execute(event_id=event_id, going_count=going, capacity=capacity, now=NOW))


def test_a_new_row_is_pending_with_the_fill_rate_of_the_snapshot() -> None:
    facts = make_event_facts(capacity=99)
    metrics = InMemoryEventMetricRepository()
    weekly = InMemoryWeeklyMetricRepository(metrics.calls)
    use_case = ApplyStartSnapshotUseCase(metrics, weekly, FakeEventReader(facts))

    _run(use_case, facts.event_id, going=8, capacity=10)

    row = metrics.rows[facts.event_id]
    assert row.type is EventType.PUBLIC
    assert (row.start_at, row.week_start, row.category_id) == (
        START_AT,
        WEEK,
        facts.category_id,
    )
    assert row.recording_status is MetricRecordingStatus.PENDING
    assert (row.participant_records, row.author_record, row.confirmations) == (0, False, None)
    assert row.attendance_rate_percent is None
    # Capacity comes from the payload; 8 of 10 is 80 (BRQ-13 AC18).
    assert (row.participants_at_start, row.capacity, row.fill_rate_percent) == (8, 10, 80)
    assert weekly.weeks == {}


def test_an_evaluated_row_keeps_its_counts_and_gets_the_fill_rate() -> None:
    existing = make_event_metric(participants_at_start=None, fill_rate_percent=None)
    metrics = InMemoryEventMetricRepository(existing)
    events = FakeEventReader()
    use_case = ApplyStartSnapshotUseCase(
        metrics, InMemoryWeeklyMetricRepository(metrics.calls, {WEEK: 4}), events
    )

    _run(use_case, existing.event_id, going=1, capacity=3)

    row = metrics.rows[existing.event_id]
    assert (row.participants_at_start, row.fill_rate_percent) == (1, 33)
    assert (row.recording_status, row.participant_records, row.attendance_rate_percent) == (
        MetricRecordingStatus.RECORDED,
        3,
        75,
    )
    assert row.updated_at == NOW
    assert events.get_event_calls == 0


def test_an_unknown_event_raises_and_a_cancelled_one_is_skipped() -> None:
    cancelled = make_event_facts(state="cancelled")
    metrics = InMemoryEventMetricRepository()
    use_case = ApplyStartSnapshotUseCase(
        metrics, InMemoryWeeklyMetricRepository(metrics.calls), FakeEventReader(cancelled)
    )

    with pytest.raises(EventFactsMissingError):
        _run(use_case, uuid4(), going=1, capacity=2)
    _run(use_case, cancelled.event_id, going=1, capacity=2)

    assert metrics.rows == {}
