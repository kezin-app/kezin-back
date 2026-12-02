from collections.abc import Sequence
from uuid import UUID

from app.common.contracts.event_membership import EventMembershipReader
from app.modules.events.application.dto import EventIdPageDto
from app.modules.events.domain.entities import FeedCriteria
from app.modules.events.domain.interfaces.repositories import EventRepository


async def select_event_ids(
    *,
    events: EventRepository,
    membership: EventMembershipReader,
    criteria: FeedCriteria,
    has_free_seats: bool,
    page_number: int,
    limit: int,
) -> EventIdPageDto:
    """One page of the selection in feed order, and the size of the whole selection.

    Seats belong to participations, so `has_free_seats` cannot be a SQL condition: the whole
    ordered selection is read, the full events are dropped (an event without participations has
    free seats), and the page is cut from what is left. The feed and its count both come from
    here, so `total_items` and the count of the same filters always agree (BRQ-03 AC5).
    """
    offset = (page_number - 1) * limit
    if not has_free_seats:
        ids = await events.select_feed_event_ids(criteria, offset=offset, limit=limit)
        return EventIdPageDto(ids=tuple(ids), total_items=await events.count_feed_events(criteria))
    free = await _with_free_seats(await events.select_feed_event_ids(criteria), membership)
    return EventIdPageDto(ids=tuple(free[offset : offset + limit]), total_items=len(free))


async def _with_free_seats(ids: Sequence[UUID], membership: EventMembershipReader) -> list[UUID]:
    counts = await membership.get_counts(ids)
    return [
        event_id for event_id in ids if event_id not in counts or counts[event_id].seats_left > 0
    ]
