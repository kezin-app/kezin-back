"""The event state machine (events.md §3; `_lifecycle.md`)."""

import pytest

from app.modules.events.domain.enums import EventState
from app.modules.events.domain.rules.lifecycle import (
    ALLOWED_TRANSITIONS,
    is_frozen,
    is_transition_allowed,
)
from tests.factories.events import NOW

LEGAL = {
    (EventState.DRAFT, EventState.UNDER_REVIEW),
    (EventState.DRAFT, EventState.PUBLISHED),
    (EventState.DRAFT, EventState.CANCELLED),
    (EventState.UNDER_REVIEW, EventState.PUBLISHED),
    (EventState.UNDER_REVIEW, EventState.DRAFT),
    (EventState.UNDER_REVIEW, EventState.CANCELLED),
    (EventState.PUBLISHED, EventState.DRAFT),
    (EventState.PUBLISHED, EventState.HIDDEN),
    (EventState.PUBLISHED, EventState.CANCELLED),
    (EventState.PUBLISHED, EventState.COMPLETED),
    (EventState.HIDDEN, EventState.PUBLISHED),
}


@pytest.mark.parametrize("source", list(EventState))
@pytest.mark.parametrize("target", list(EventState))
def test_only_the_transitions_of_the_state_machine_are_allowed(
    source: EventState, target: EventState
) -> None:
    assert is_transition_allowed(source, target) is ((source, target) in LEGAL)


def test_cancelled_and_completed_are_final() -> None:
    assert ALLOWED_TRANSITIONS[EventState.CANCELLED] == frozenset()
    assert ALLOWED_TRANSITIONS[EventState.COMPLETED] == frozenset()


@pytest.mark.parametrize("state", [EventState.DRAFT, EventState.UNDER_REVIEW, EventState.HIDDEN])
def test_an_ever_published_event_in_a_non_live_state_is_frozen(state: EventState) -> None:
    assert is_frozen(state, NOW) is True
    assert is_frozen(state, None) is False


def test_a_published_event_is_never_frozen() -> None:
    assert is_frozen(EventState.PUBLISHED, NOW) is False
