from app.modules.events.domain.enums import EventAudience, EventState, EventType

NON_AUTHOR_VISIBLE_STATES = frozenset(
    {EventState.PUBLISHED, EventState.COMPLETED, EventState.CANCELLED}
)


def is_visible_to_non_author(state: EventState) -> bool:
    """A frozen event (draft, under review or hidden) is never visible to anyone but its author."""
    return state in NON_AUTHOR_VISIBLE_STATES


def decide_audience(
    *,
    event_type: EventType,
    is_signed_in: bool,
    is_going: bool,
    has_open_request: bool,
    has_join_right: bool,
) -> EventAudience | None:
    """The page a non-author gets, or None when the event must look like it does not exist.

    A going participant sees the member page of a Public or Private Event. A signed-in
    outsider sees a Public Event as `public`, and a Private Event as `restricted` only when
    a request, a waitlist entry or a join right ties them to it (Decision Q-EVENTS-3).
    """
    if is_going:
        return EventAudience.MEMBER
    if event_type is EventType.PUBLIC:
        return EventAudience.PUBLIC if is_signed_in else EventAudience.GUEST
    if is_signed_in and (has_open_request or has_join_right):
        return EventAudience.RESTRICTED
    return None
