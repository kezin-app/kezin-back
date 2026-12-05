"""Fictional data and in-memory doubles for the analytics tests."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from app.common.contracts.event_facts import EventFacts, EventViewerSummary
from app.modules.analytics.domain.entities import DailyCounterKey, EventMetric, WeekEventCounts
from app.modules.analytics.domain.enums import EventType, MetricRecordingStatus
from app.modules.analytics.domain.rules.metric_week import metric_week_start

# Tuesday 2026-12-01 10:00 UTC = 15:00 Asia/Almaty; its week starts Monday 2026-11-30.
START_AT = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
WEEK = date(2026, 11, 30)
NOW = datetime(2026, 12, 5, 9, 30, tzinfo=UTC)

EventState = Literal["draft", "under_review", "published", "hidden", "cancelled", "completed"]


def make_event_facts(
    *,
    event_id: UUID | None = None,
    state: EventState = "published",
    start_at: datetime = START_AT,
    capacity: int = 10,
    category_id: UUID | None = None,
    type: Literal["public", "private"] = "public",
) -> EventFacts:
    return EventFacts(
        event_id=event_id or uuid4(),
        organizer_id=uuid4(),
        type=type,
        state=state,
        title="Board games night",
        category_id=category_id or uuid4(),
        city_id=uuid4(),
        start_at=start_at,
        end_at=start_at + timedelta(hours=2),
        capacity=capacity,
        join_policy="open",
        restriction=None,
        place_id=None,
        place_name=None,
        location_text="Fictional street 1",
        location_lat=43.2,
        location_lng=76.9,
        meeting_point_text=None,
        cover_media_id=None,
        cancelled_at=None,
        first_published_at=start_at - timedelta(days=3),
        last_material_change_at=None,
        review_round=0,
    )


def make_event_metric(
    *,
    event_id: UUID | None = None,
    start_at: datetime = START_AT,
    recording_status: MetricRecordingStatus = MetricRecordingStatus.RECORDED,
    participant_records: int = 3,
    author_record: bool = True,
    confirmations: int | None = 4,
    attendance_rate_percent: int | None = 75,
    participants_at_start: int | None = 8,
    capacity: int = 10,
    fill_rate_percent: int | None = 80,
    updated_at: datetime = NOW,
) -> EventMetric:
    return EventMetric(
        event_id=event_id or uuid4(),
        type=EventType.PUBLIC,
        category_id=uuid4(),
        start_at=start_at,
        week_start=metric_week_start(start_at),
        recording_status=recording_status,
        participant_records=participant_records,
        author_record=author_record,
        confirmations=confirmations,
        attendance_rate_percent=attendance_rate_percent,
        participants_at_start=participants_at_start,
        capacity=capacity,
        fill_rate_percent=fill_rate_percent,
        updated_at=updated_at,
    )


class InMemoryEventMetricRepository:
    def __init__(self, *metrics: EventMetric) -> None:
        self.rows: dict[UUID, EventMetric] = {metric.event_id: metric for metric in metrics}
        self.calls: list[str] = []

    async def lock_event(self, event_id: UUID) -> None:
        self.calls.append(f"lock_event:{event_id}")

    async def get(self, event_id: UUID) -> EventMetric | None:
        return self.rows.get(event_id)

    async def save(self, metric: EventMetric) -> None:
        self.calls.append(f"save:{metric.event_id}")
        self.rows[metric.event_id] = metric

    async def delete(self, event_id: UUID) -> EventMetric | None:
        return self.rows.pop(event_id, None)

    async def list_week_counts(self, week_start: date) -> Sequence[WeekEventCounts]:
        return [
            WeekEventCounts(row.recording_status, row.participant_records, row.author_record)
            for row in self.rows.values()
            if row.week_start == week_start
        ]


class InMemoryWeeklyMetricRepository:
    def __init__(self, calls: list[str], weeks: Mapping[date, int] | None = None) -> None:
        self.weeks: dict[date, tuple[int, datetime | None]] = {
            week: (value, None) for week, value in (weeks or {}).items()
        }
        self.calls = calls

    async def lock_week(self, week_start: date) -> None:
        self.calls.append(f"lock_week:{week_start}")

    async def get(self, week_start: date) -> int | None:
        stored = self.weeks.get(week_start)
        return None if stored is None else stored[0]

    async def save(
        self, week_start: date, weekly_attended_participations: int, now: datetime
    ) -> None:
        self.calls.append(f"save_week:{week_start}")
        self.weeks[week_start] = (weekly_attended_participations, now)


class FakeEventReader:
    def __init__(self, *facts: EventFacts) -> None:
        self.facts = {item.event_id: item for item in facts}
        self.get_event_calls = 0

    async def get_event(self, event_id: UUID) -> EventFacts | None:
        self.get_event_calls += 1
        return self.facts.get(event_id)

    async def get_events(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventFacts]:
        return {item: self.facts[item] for item in event_ids if item in self.facts}

    async def list_upcoming_event_ids_by_organizer(self, organizer_id: UUID) -> Sequence[UUID]:
        return []

    async def get_viewer_summaries(
        self, event_ids: Sequence[UUID], viewer_id: UUID, language: str
    ) -> Mapping[UUID, EventViewerSummary]:
        return {}

    async def list_recommended_event_ids(
        self,
        city_id: UUID,
        category_ids: Sequence[UUID],
        starting_after: datetime,
        limit: int,
    ) -> Sequence[UUID]:
        return []


def moved(metric: EventMetric, start_at: datetime) -> EventMetric:
    return replace(metric, start_at=start_at, week_start=metric_week_start(start_at))


@dataclass
class FakeDailyCounterRepository:
    counts: dict[DailyCounterKey, int] = field(default_factory=dict)
    touched_at: list[datetime] = field(default_factory=list)

    async def add(self, key: DailyCounterKey, amount: int, *, now: datetime) -> None:
        self.counts[key] = self.counts.get(key, 0) + amount
        self.touched_at.append(now)

    async def subtract_if_possible(
        self, key: DailyCounterKey, amount: int, *, now: datetime
    ) -> bool:
        if self.counts.get(key, 0) < amount:
            return False
        self.counts[key] -= amount
        self.touched_at.append(now)
        return True
