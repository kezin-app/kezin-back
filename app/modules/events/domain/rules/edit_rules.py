from datetime import datetime, timedelta

from app.modules.events.domain.entities import EventRestriction

NEAR_START_WINDOW = timedelta(hours=2)


def restriction_is_tightened(
    before: EventRestriction | None, after: EventRestriction | None
) -> bool:
    """True when `after` excludes someone `before` admitted (BRQ-04 A9, Decision Q-EVENTS-11).

    Adding a restriction, adding or changing the gender, raising the minimum age or lowering the
    maximum age tighten it; removing a limit, widening one or changing only the justification do
    not.
    """
    if after is None:
        return False
    if before is None:
        return True
    if after.gender is not None and after.gender is not before.gender:
        return True
    if after.age_min is not None and (before.age_min is None or after.age_min > before.age_min):
        return True
    return after.age_max is not None and (before.age_max is None or after.age_max < before.age_max)


def capacity_fits_joined(capacity: int, joined_count: int) -> bool:
    """Capacity counts the Organizer, so seats are `capacity - 1` (BRQ-04 A9, AC6)."""
    return capacity - 1 >= joined_count


def is_near_start(start_at: datetime, now: datetime) -> bool:
    """An edit inside the last two hours before the start is tracked for A8."""
    return start_at - now <= NEAR_START_WINDOW


def counted_as_cancellation(
    *, left_after_change_count: int, confirmed_count_at_change: int, within_two_hours_of_start: bool
) -> bool:
    """BRQ-04 A8: at least half of those confirmed left after a change made inside two hours."""
    return (
        within_two_hours_of_start
        and confirmed_count_at_change > 0
        and left_after_change_count * 2 >= confirmed_count_at_change
    )
