from datetime import UTC, datetime, timedelta

import pytest

from app.modules.events.domain.enums import AuthorAction, EventState, EventType
from app.modules.events.domain.rules.author_actions import (
    available_author_actions,
    cancellation_would_count,
)

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
FIRST_PUBLISHED = NOW - timedelta(days=1)


def _actions(
    *,
    event_type: EventType = EventType.PUBLIC,
    state: EventState = EventState.PUBLISHED,
    first_published_at: datetime | None = FIRST_PUBLISHED,
    start_in: timedelta = timedelta(days=2),
    duration: timedelta = timedelta(hours=3),
) -> tuple[AuthorAction, ...]:
    return available_author_actions(
        event_type=event_type,
        state=state,
        first_published_at=first_published_at,
        start_at=NOW + start_in,
        end_at=NOW + start_in + duration,
        now=NOW,
    )


def test_a_public_event_has_no_invitation_link_and_cancel_is_last() -> None:
    assert _actions() == (AuthorAction.EDIT, AuthorAction.DUPLICATE, AuthorAction.CANCEL)


def test_a_private_event_before_its_start_has_the_invitation_link() -> None:
    assert _actions(event_type=EventType.PRIVATE) == (
        AuthorAction.EDIT,
        AuthorAction.DUPLICATE,
        AuthorAction.INVITE_LINK,
        AuthorAction.CANCEL,
    )


def test_a_started_private_event_loses_edit_and_the_invitation_link() -> None:
    assert _actions(event_type=EventType.PRIVATE, start_in=-timedelta(hours=1)) == (
        AuthorAction.DUPLICATE,
        AuthorAction.CANCEL,
    )


def test_an_event_that_ended_can_only_be_duplicated() -> None:
    assert _actions(start_in=-timedelta(days=1)) == (AuthorAction.DUPLICATE,)


@pytest.mark.parametrize("state", [EventState.CANCELLED, EventState.COMPLETED])
def test_a_cancelled_or_completed_event_can_only_be_duplicated(state: EventState) -> None:
    assert _actions(event_type=EventType.PRIVATE, state=state) == (AuthorAction.DUPLICATE,)


def test_an_event_under_review_can_be_edited_and_cancelled_but_has_no_invitation_link() -> None:
    assert _actions(event_type=EventType.PRIVATE, state=EventState.UNDER_REVIEW) == (
        AuthorAction.EDIT,
        AuthorAction.DUPLICATE,
        AuthorAction.CANCEL,
    )


def test_a_returned_draft_can_be_cancelled_only_when_it_was_published_before() -> None:
    assert AuthorAction.CANCEL in _actions(state=EventState.DRAFT)
    assert AuthorAction.CANCEL not in _actions(state=EventState.DRAFT, first_published_at=None)


def test_a_hidden_event_offers_the_author_nothing() -> None:
    assert _actions(state=EventState.HIDDEN) == ()


@pytest.mark.parametrize(
    ("state", "joined", "confirmed", "started", "counts"),
    [
        (EventState.PUBLISHED, 3, 1, False, True),
        (EventState.PUBLISHED, 0, 0, False, False),
        (EventState.UNDER_REVIEW, 3, 3, False, False),
        (EventState.PUBLISHED, 3, 0, True, False),
        (EventState.PUBLISHED, 3, 1, True, True),
    ],
)
def test_the_cancellation_counts_unless_nobody_joined_or_nobody_confirmed_at_start(
    state: EventState, joined: int, confirmed: int, started: bool, counts: bool
) -> None:
    start_at = NOW - timedelta(hours=1) if started else NOW + timedelta(hours=1)

    assert (
        cancellation_would_count(
            state=state,
            joined_count=joined,
            confirmed_count=confirmed,
            start_at=start_at,
            now=NOW,
        )
        is counts
    )
