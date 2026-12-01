from datetime import datetime

from app.modules.events.domain.enums import ActorKind, EventState


def counts_as_cancellation(
    *,
    state: EventState,
    cancelled_by: ActorKind,
    joined_count: int,
    confirmed_count: int,
    start_at: datetime,
    now: datetime,
) -> bool:
    """Whether a cancellation goes into the organizer's 90-day figure (BRQ-04 R9, A6, A10).

    Not counted: cancelled by a moderator or the system, from review, with nobody joined, or at
    or after the start when nobody besides the organizer confirmed (Decision Q-EVENTS-6).
    """
    if cancelled_by is not ActorKind.ORGANIZER or state is EventState.UNDER_REVIEW:
        return False
    if joined_count == 0:
        return False
    return not (now >= start_at and confirmed_count == 0)
