"""In-memory doubles for analytics unit tests."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from app.common.contracts.event_facts import EventFacts
from app.modules.analytics.domain.entities import DailyCounterKey


def make_event_facts(
    *,
    start_at: datetime = datetime(2026, 12, 10, 15, 0, tzinfo=UTC),
    type: Literal["public", "private"] = "public",
    category_id: UUID | None = None,
) -> EventFacts:
    return EventFacts(
        event_id=uuid4(),
        organizer_id=uuid4(),
        type=type,
        state="published",
        title="Board games night",
        category_id=category_id or uuid4(),
        city_id=uuid4(),
        start_at=start_at,
        end_at=start_at + timedelta(hours=2),
        capacity=10,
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


@dataclass
class FakeEventReader:
    """Answers `get_event` from `events` and counts the reads."""

    events: dict[UUID, EventFacts] = field(default_factory=dict)
    reads: int = 0

    def add(self, facts: EventFacts) -> EventFacts:
        self.events[facts.event_id] = facts
        return facts

    async def get_event(self, event_id: UUID) -> EventFacts | None:
        self.reads += 1
        return self.events.get(event_id)

    async def get_events(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventFacts]:
        return {
            event_id: self.events[event_id] for event_id in event_ids if event_id in self.events
        }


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
