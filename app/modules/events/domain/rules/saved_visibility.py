from app.modules.events.domain.enums import EventType


def is_saved_event_listed(
    *,
    event_type: EventType,
    is_organizer: bool,
    is_going: bool,
    organizer_blocked_viewer: bool,
) -> bool:
    """Whether a saved event (already published, completed or cancelled) is still listed.

    An organizer who blocked the viewer hides their events, as on the event page. A Private
    Event is listed only while the viewer organizes it or is going (Decision Q-SAVE); a Public
    Event stays listed whatever its state, so a cancelled one shows as a dimmed card.
    """
    if organizer_blocked_viewer:
        return False
    if event_type is EventType.PRIVATE:
        return is_organizer or is_going
    return True
