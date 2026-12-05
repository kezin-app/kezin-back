"""Which section of My events an item belongs to (Decision Q-PLANS-1; BRQ-08 S1, A3).

The repository applies the same split in SQL (`PlanItemRepository.list_for_user`); this function
is the single statement of the rule and is what the tests check the query against.
"""

from datetime import datetime

from app.modules.plans.domain.enums import PlanItemRelation, PlanItemRole, PlanSection


def section_of(
    now: datetime, *, start_at: datetime, end_at: datetime, cancelled_at: datetime | None
) -> PlanSection:
    """Upcoming until the end; a cancelled event moves to past at its start (A3)."""
    if end_at > now and not (cancelled_at is not None and start_at <= now):
        return PlanSection.UPCOMING
    return PlanSection.PAST


def is_listed_in_past(role: PlanItemRole, relation: PlanItemRelation) -> bool:
    """Past holds organized events and participations (going); a request or a waitlist entry
    that never became a participation has no past meaning (`plans.md` §2; D-PLN-61)."""
    return role is PlanItemRole.ORGANIZER or relation is PlanItemRelation.GOING
