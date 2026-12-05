import pytest

from app.modules.events.domain.enums import EventAudience, EventState, EventType
from app.modules.events.domain.rules.event_audience import (
    decide_audience,
    is_visible_to_non_author,
)


@pytest.mark.parametrize(
    ("state", "visible"),
    [
        (EventState.PUBLISHED, True),
        (EventState.COMPLETED, True),
        (EventState.CANCELLED, True),
        (EventState.DRAFT, False),
        (EventState.UNDER_REVIEW, False),
        (EventState.HIDDEN, False),
    ],
)
def test_a_non_author_sees_only_published_completed_and_cancelled_events(
    state: EventState, visible: bool
) -> None:
    assert is_visible_to_non_author(state) is visible


def _decide(
    event_type: EventType,
    *,
    signed_in: bool = True,
    going: bool = False,
    request: bool = False,
    right: bool = False,
) -> EventAudience | None:
    return decide_audience(
        event_type=event_type,
        is_signed_in=signed_in,
        is_going=going,
        has_open_request=request,
        has_join_right=right,
    )


@pytest.mark.parametrize("event_type", list(EventType))
def test_a_going_participant_gets_the_member_page_of_any_event(event_type: EventType) -> None:
    assert _decide(event_type, going=True) is EventAudience.MEMBER


def test_a_public_event_is_a_guest_page_without_a_token_and_a_public_page_with_one() -> None:
    assert _decide(EventType.PUBLIC, signed_in=False) is EventAudience.GUEST
    assert _decide(EventType.PUBLIC) is EventAudience.PUBLIC
    assert _decide(EventType.PUBLIC, request=True) is EventAudience.PUBLIC


@pytest.mark.parametrize(("request_open", "right"), [(True, False), (False, True), (True, True)])
def test_a_private_event_shows_the_restricted_page_to_a_viewer_tied_to_it(
    request_open: bool, right: bool
) -> None:
    assert _decide(EventType.PRIVATE, request=request_open, right=right) is EventAudience.RESTRICTED


def test_a_private_event_is_hidden_from_everyone_else() -> None:
    assert _decide(EventType.PRIVATE) is None
    assert _decide(EventType.PRIVATE, signed_in=False) is None
    assert _decide(EventType.PRIVATE, signed_in=False, request=True, right=True) is None
