import asyncio
from uuid import uuid4

from app.modules.analytics.application.use_cases.drop_event_metrics import (
    DropEventMetricsUseCase,
)
from tests.analytics.fakes import (
    NOW,
    WEEK,
    InMemoryEventMetricRepository,
    InMemoryWeeklyMetricRepository,
    make_event_metric,
)


def test_cancellation_deletes_the_row_and_recomputes_its_week() -> None:
    cancelled = make_event_metric(participant_records=3, author_record=True)
    kept = make_event_metric(participant_records=1, author_record=True)
    metrics = InMemoryEventMetricRepository(cancelled, kept)
    weekly = InMemoryWeeklyMetricRepository(metrics.calls, {WEEK: 6})

    asyncio.run(
        DropEventMetricsUseCase(metrics, weekly).execute(event_id=cancelled.event_id, now=NOW)
    )

    assert set(metrics.rows) == {kept.event_id}
    assert weekly.weeks[WEEK] == (2, NOW)
    assert metrics.calls[0] == f"lock_event:{cancelled.event_id}"


def test_cancellation_of_an_event_without_a_row_changes_nothing() -> None:
    metrics = InMemoryEventMetricRepository()
    weekly = InMemoryWeeklyMetricRepository(metrics.calls, {WEEK: 6})

    asyncio.run(DropEventMetricsUseCase(metrics, weekly).execute(event_id=uuid4(), now=NOW))

    assert weekly.weeks[WEEK] == (6, None)
    assert not any(call.startswith("lock_week") for call in metrics.calls)
