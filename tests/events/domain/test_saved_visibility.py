import pytest

from app.modules.events.domain.enums import EventType
from app.modules.events.domain.rules.saved_visibility import is_saved_event_listed


@pytest.mark.parametrize(
    ("event_type", "is_organizer", "is_going", "blocked", "listed"),
    [
        (EventType.PUBLIC, False, False, False, True),
        (EventType.PUBLIC, False, False, True, False),
        (EventType.PRIVATE, False, False, False, False),
        (EventType.PRIVATE, False, True, False, True),
        (EventType.PRIVATE, True, False, False, True),
        (EventType.PRIVATE, False, True, True, False),
    ],
)
def test_a_saved_event_is_listed_by_type_membership_and_the_organizers_block(
    event_type: EventType, is_organizer: bool, is_going: bool, blocked: bool, listed: bool
) -> None:
    assert (
        is_saved_event_listed(
            event_type=event_type,
            is_organizer=is_organizer,
            is_going=is_going,
            organizer_blocked_viewer=blocked,
        )
        is listed
    )
