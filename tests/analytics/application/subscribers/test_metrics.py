import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from app.common.events.envelope import EventEnvelope
from app.core.dependencies import build_event_registry
from app.modules.analytics.application.subscribers.metrics import metrics_subscribers
from app.modules.analytics.domain.enums import MetricRecordingStatus
from tests.analytics.fakes import (
    NOW,
    START_AT,
    WEEK,
    FakeEventReader,
    InMemoryEventMetricRepository,
    InMemoryWeeklyMetricRepository,
    make_event_facts,
)


class _Clock:
    def __init__(self) -> None:
        self.reads = 0

    def __call__(self) -> datetime:
        self.reads += 1
        return NOW


def _envelope(name: str, version: int, event_id: UUID, payload: dict[str, Any]) -> EventEnvelope:
    return EventEnvelope(
        outbox_id=uuid4(),
        name=name,
        version=version,
        occurred_at=NOW,
        aggregate_type="event",
        aggregate_id=event_id,
        aggregate_seq=1,
        payload=payload,
    )


def _build(
    facts: Any,
) -> tuple[Any, InMemoryEventMetricRepository, InMemoryWeeklyMetricRepository, _Clock]:
    metrics = InMemoryEventMetricRepository()
    weekly = InMemoryWeeklyMetricRepository(metrics.calls)
    clock = _Clock()
    subscribers = metrics_subscribers(
        lambda _session: metrics,
        lambda _session: weekly,
        lambda _session: FakeEventReader(facts),
        clock,
    )
    return {item.name: item for item in subscribers}, metrics, weekly, clock


def test_the_subscribers_listen_to_registered_events_with_stable_names() -> None:
    subscribers, *_ = _build(make_event_facts())
    events = build_event_registry()

    assert {name: (item.event_name, item.event_version) for name, item in subscribers.items()} == {
        "analytics.upsert_metrics_on_evaluated": ("attendances.event.evaluated", 1),
        "analytics.upsert_metrics_on_corrected": ("attendances.recording.corrected", 1),
        "analytics.apply_start_snapshot": ("participations.event.start_snapshotted", 1),
        "analytics.drop_metrics_on_cancelled": ("events.event.cancelled", 2),
    }
    assert all(events.has(item.event_name, item.event_version) for item in subscribers.values())


def test_the_stored_text_payloads_are_parsed_and_the_clock_is_read_once_per_delivery() -> None:
    facts = make_event_facts()
    subscribers, metrics, weekly, clock = _build(facts)
    organizer = uuid4()
    payload = {
        "event_id": str(facts.event_id),
        "organizer_id": str(organizer),
        "start_at": START_AT.isoformat(),
        "recording_status": "recorded",
        "participant_user_ids": [str(organizer), str(uuid4()), str(uuid4())],
        "confirmations_count": 3,
        "corrected_at": datetime(2026, 12, 4, tzinfo=UTC).isoformat(),
    }

    asyncio.run(
        subscribers["analytics.upsert_metrics_on_corrected"].handle(
            _envelope("attendances.recording.corrected", 1, facts.event_id, payload),
            None,  # type: ignore[arg-type]
        )
    )

    row = metrics.rows[facts.event_id]
    assert row.recording_status is MetricRecordingStatus.RECORDED
    assert (row.participant_records, row.attendance_rate_percent) == (2, 67)
    assert weekly.weeks[WEEK] == (3, NOW)
    assert clock.reads == 1


def test_snapshot_and_cancellation_payloads_reach_their_use_cases() -> None:
    facts = make_event_facts()
    subscribers, metrics, _weekly, clock = _build(facts)

    asyncio.run(
        subscribers["analytics.apply_start_snapshot"].handle(
            _envelope(
                "participations.event.start_snapshotted",
                1,
                facts.event_id,
                {
                    "event_id": str(facts.event_id),
                    "going_count": 8,
                    "confirmed_count": 6,
                    "capacity": 10,
                    "snapshotted_at": START_AT.isoformat(),
                },
            ),
            None,  # type: ignore[arg-type]
        )
    )
    assert metrics.rows[facts.event_id].fill_rate_percent == 80

    asyncio.run(
        subscribers["analytics.drop_metrics_on_cancelled"].handle(
            _envelope(
                "events.event.cancelled", 2, facts.event_id, {"event_id": str(facts.event_id)}
            ),
            None,  # type: ignore[arg-type]
        )
    )
    assert metrics.rows == {}
    assert clock.reads == 2
