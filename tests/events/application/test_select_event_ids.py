import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.common.contracts.event_membership import EventParticipationCounts
from app.modules.events.application.operations.select_event_ids_operation import (
    select_event_ids,
)
from app.modules.events.domain.entities import FeedCriteria

NOW = datetime(2026, 12, 2, 7, 0, tzinfo=UTC)
CRITERIA = FeedCriteria(
    city_id=uuid4(),
    now=NOW,
    starts_after=NOW,
    excluded_organizer_ids=frozenset(),
    category_ids=(),
    languages=(),
    date_from=None,
    date_to=None,
    district_id=None,
    query=None,
    ranking=None,
)


class FakeEvents:
    def __init__(self, ids: Sequence[UUID]) -> None:
        self._ids = list(ids)
        self.paged_reads = 0

    async def select_feed_event_ids(
        self, criteria: FeedCriteria, *, offset: int = 0, limit: int | None = None
    ) -> list[UUID]:
        if limit is None:
            return self._ids
        self.paged_reads += 1
        return self._ids[offset : offset + limit]

    async def count_feed_events(self, criteria: FeedCriteria) -> int:
        return len(self._ids)


class FakeMembership:
    def __init__(self, seats_left: dict[UUID, int]) -> None:
        self._seats_left = seats_left

    async def get_counts(self, event_ids: Sequence[UUID]) -> dict[UUID, EventParticipationCounts]:
        return {
            event_id: EventParticipationCounts(event_id, 1, self._seats_left[event_id], 0, 0, 0, 0)
            for event_id in event_ids
            if event_id in self._seats_left
        }


def _select(events: FakeEvents, membership: FakeMembership, *, free: bool, page: int, limit: int):
    return asyncio.run(
        select_event_ids(
            events=events,  # type: ignore[arg-type]
            membership=membership,  # type: ignore[arg-type]
            criteria=CRITERIA,
            has_free_seats=free,
            page_number=page,
            limit=limit,
        )
    )


def test_without_the_filter_the_page_is_read_from_the_database_page() -> None:
    ids = [uuid4() for _ in range(5)]
    events = FakeEvents(ids)

    result = _select(events, FakeMembership({}), free=False, page=2, limit=2)

    assert result.ids == tuple(ids[2:4])
    assert result.total_items == 5


def test_full_events_are_dropped_before_the_page_is_cut_and_counted() -> None:
    ids = [uuid4() for _ in range(6)]
    membership = FakeMembership({ids[0]: 0, ids[2]: 3, ids[3]: 0})
    events = FakeEvents(ids)

    first = _select(events, membership, free=True, page=1, limit=2)
    second = _select(events, membership, free=True, page=2, limit=2)

    assert first.ids == (ids[1], ids[2])
    assert second.ids == (ids[4], ids[5])
    assert first.total_items == second.total_items == 4
