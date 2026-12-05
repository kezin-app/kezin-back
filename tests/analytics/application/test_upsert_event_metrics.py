import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest

from app.modules.analytics.application.use_cases.upsert_event_metrics import (
    UpsertEventMetricsUseCase,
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


def _run(
    use_case: UpsertEventMetricsUseCase,
    event_id: object,
    *,
    organizer_id: object = None,
    status: MetricRecordingStatus = MetricRecordingStatus.RECORDED,
    participants: int = 4,
    confirmations: int = 5,
    start_at: object = START_AT,
    is_correction: bool = False,
) -> None:
    organizer = organizer_id or uuid4()
    ids = [organizer, *(uuid4() for _ in range(participants))]
    asyncio.run(
        use_case.execute(
            event_id=event_id,  # type: ignore[arg-type]
            organizer_id=organizer,  # type: ignore[arg-type]
            start_at=start_at,  # type: ignore[arg-type]
            recording_status=status,
            participant_user_ids=ids,  # type: ignore[arg-type]
            confirmations_count=confirmations,
            is_correction=is_correction,
            now=NOW,
        )
    )


def test_a_new_recorded_event_takes_its_facts_and_counts_the_week() -> None:
    facts = make_event_facts(capacity=12, type="private")
    metrics = InMemoryEventMetricRepository()
    weekly = InMemoryWeeklyMetricRepository(metrics.calls)
    use_case = UpsertEventMetricsUseCase(metrics, weekly, FakeEventReader(facts))

    _run(use_case, facts.event_id, participants=4, confirmations=5)

    row = metrics.rows[facts.event_id]
    assert row.type is EventType.PRIVATE
    assert row.category_id == facts.category_id
    assert row.capacity == 12
    assert row.week_start == WEEK
    assert row.recording_status is MetricRecordingStatus.RECORDED
    assert (row.participant_records, row.author_record, row.confirmations) == (4, True, 5)
    assert row.attendance_rate_percent == 80
    assert (row.participants_at_start, row.fill_rate_percent) == (None, None)
    assert row.updated_at == NOW
    # The Organizer's automatic record counts in the week (BRQ-06 R7).
    assert weekly.weeks[WEEK] == (5, NOW)
    assert metrics.calls == [
        f"lock_event:{facts.event_id}",
        f"save:{facts.event_id}",
        f"lock_week:{WEEK}",
        f"save_week:{WEEK}",
    ]


def test_an_existing_row_keeps_its_snapshot_and_its_facts_are_not_read_again() -> None:
    existing = make_event_metric(
        recording_status=MetricRecordingStatus.PENDING,
        participant_records=0,
        author_record=False,
        confirmations=None,
        attendance_rate_percent=None,
        participants_at_start=8,
        fill_rate_percent=80,
    )
    metrics = InMemoryEventMetricRepository(existing)
    events = FakeEventReader()
    use_case = UpsertEventMetricsUseCase(
        metrics, InMemoryWeeklyMetricRepository(metrics.calls), events
    )

    _run(use_case, existing.event_id, participants=2, confirmations=0)

    row = metrics.rows[existing.event_id]
    assert (row.participants_at_start, row.fill_rate_percent, row.capacity) == (8, 80, 10)
    assert row.category_id == existing.category_id
    assert row.attendance_rate_percent is None  # 0 confirmations is "n/a"
    assert events.get_event_calls == 0


def test_a_not_recorded_event_has_no_rate_no_author_record_and_an_empty_week_is_not_created() -> (
    None
):
    facts = make_event_facts()
    metrics = InMemoryEventMetricRepository()
    weekly = InMemoryWeeklyMetricRepository(metrics.calls)
    use_case = UpsertEventMetricsUseCase(metrics, weekly, FakeEventReader(facts))

    _run(use_case, facts.event_id, status=MetricRecordingStatus.NOT_RECORDED, participants=0)

    row = metrics.rows[facts.event_id]
    assert (row.author_record, row.attendance_rate_percent) == (False, None)
    assert weekly.weeks == {}


def test_a_correction_to_not_recorded_writes_zero_to_an_existing_week() -> None:
    existing = make_event_metric(participant_records=3, author_record=True)
    metrics = InMemoryEventMetricRepository(existing)
    weekly = InMemoryWeeklyMetricRepository(metrics.calls, {WEEK: 4})
    use_case = UpsertEventMetricsUseCase(metrics, weekly, FakeEventReader())

    _run(
        use_case,
        existing.event_id,
        status=MetricRecordingStatus.NOT_RECORDED,
        participants=0,
        is_correction=True,
    )

    assert weekly.weeks[WEEK] == (0, NOW)


def test_a_moved_start_recomputes_the_old_and_the_new_week_in_ascending_order() -> None:
    existing = make_event_metric(start_at=START_AT + timedelta(days=7), participant_records=3)
    later_week = existing.week_start
    metrics = InMemoryEventMetricRepository(existing)
    weekly = InMemoryWeeklyMetricRepository(metrics.calls, {later_week: 4})
    use_case = UpsertEventMetricsUseCase(metrics, weekly, FakeEventReader())

    _run(use_case, existing.event_id, participants=1, start_at=START_AT, is_correction=True)

    assert weekly.weeks[WEEK] == (2, NOW)
    assert weekly.weeks[later_week] == (0, NOW)
    week_locks = [call for call in metrics.calls if call.startswith("lock_week")]
    assert week_locks == [f"lock_week:{WEEK}", f"lock_week:{later_week}"]


def test_an_unchanged_week_is_not_written() -> None:
    existing = make_event_metric(participant_records=3, author_record=True)
    metrics = InMemoryEventMetricRepository(existing)
    weekly = InMemoryWeeklyMetricRepository(metrics.calls, {WEEK: 4})
    use_case = UpsertEventMetricsUseCase(metrics, weekly, FakeEventReader())

    _run(use_case, existing.event_id, participants=3, is_correction=True)

    assert weekly.weeks[WEEK] == (4, None)


def test_an_unknown_event_raises_so_the_delivery_is_retried() -> None:
    metrics = InMemoryEventMetricRepository()
    use_case = UpsertEventMetricsUseCase(
        metrics, InMemoryWeeklyMetricRepository(metrics.calls), FakeEventReader()
    )

    with pytest.raises(EventFactsMissingError):
        _run(use_case, uuid4())
    assert metrics.rows == {}


def test_a_cancelled_event_without_a_row_is_not_created() -> None:
    facts = make_event_facts(state="cancelled")
    metrics = InMemoryEventMetricRepository()
    weekly = InMemoryWeeklyMetricRepository(metrics.calls)
    use_case = UpsertEventMetricsUseCase(metrics, weekly, FakeEventReader(facts))

    _run(use_case, facts.event_id)

    assert metrics.rows == {}
    assert weekly.weeks == {}


def test_a_late_evaluation_after_a_correction_changes_nothing() -> None:
    corrected = make_event_metric(
        recording_status=MetricRecordingStatus.NOT_RECORDED,
        participant_records=0,
        author_record=False,
        attendance_rate_percent=None,
    )
    metrics = InMemoryEventMetricRepository(corrected)
    weekly = InMemoryWeeklyMetricRepository(metrics.calls, {WEEK: 0})
    use_case = UpsertEventMetricsUseCase(metrics, weekly, FakeEventReader())

    _run(use_case, corrected.event_id, participants=4)

    assert metrics.rows[corrected.event_id] == corrected
    assert weekly.weeks[WEEK] == (0, None)
    assert metrics.calls == [f"lock_event:{corrected.event_id}"]
