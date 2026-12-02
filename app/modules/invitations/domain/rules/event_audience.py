"""Who may share or invite to an event (BRQ-07 4.2, 4.3, R3, R4; D-I5)."""

from uuid import UUID


def may_see_for_sharing(
    *,
    event_type: str,
    event_state: str,
    organizer_id: UUID,
    user_id: UUID,
    is_member: bool,
) -> bool:
    """A Public Event that is Published is shared by any signed-in user; a Private Event only by
    its Organizer or a member (D-I5). The Organizer may also share an event that is not Published
    (the share payload then carries no link for a Private Event)."""
    if organizer_id == user_id:
        return True
    if event_state != "published":
        return False
    return event_type == "public" or is_member
