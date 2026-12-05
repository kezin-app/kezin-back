"""Ordering rules of the participant items (story 18-2; `plans.md` §2 "Ordering and erasure";
D-PLN-20).

A participant item is written by events of three participations aggregates: the join request
(`join_request.*`), the participation (`participation.*`; the same row and id as the request on
the approval path, but a sequence of its own) and the waitlist entry (`waitlist.*`).
`aggregate_seq` orders the events of one aggregate only, so it is compared only when the event
comes from the aggregate that wrote the item; which one that is follows from the stored row: a
going item comes from its participation, a pending or approved-while-full item from its join
request, and a plain waitlist item (no `participation_id`) from an entry whose id is not kept.
Across aggregates the live relation of participations decides: an event is applied only while
the relation it describes is the current one, and a delete only when the stored row no longer
matches the current relation.
"""

from typing import Final
from uuid import UUID

from app.modules.plans.domain.entities import PlanItem
from app.modules.plans.domain.enums import PlanItemRelation

JOIN_REQUEST_AGGREGATE: Final = "join_request"
PARTICIPATION_AGGREGATE: Final = "participation"


def item_aggregate(item: PlanItem) -> tuple[str, UUID] | None:
    """The aggregate whose event wrote the item, when the item names it."""
    if item.participation_id is None:
        return None
    if item.relation is PlanItemRelation.GOING:
        return PARTICIPATION_AGGREGATE, item.participation_id
    return JOIN_REQUEST_AGGREGATE, item.participation_id


def is_replayed(
    item: PlanItem | None, aggregate_type: str, aggregate_id: UUID, aggregate_seq: int
) -> bool:
    """An event of the item's own aggregate that is not newer than the last applied one."""
    return (
        item is not None
        and item_aggregate(item) == (aggregate_type, aggregate_id)
        and aggregate_seq <= item.source_aggregate_seq
    )


def describes_current(
    relation: PlanItemRelation,
    participation_id: UUID | None,
    current_relation: PlanItemRelation | None,
    current_participation_id: UUID | None,
) -> bool:
    """The relation an event describes (or a stored row holds) is the user's current one."""
    return relation is current_relation and participation_id == current_participation_id
