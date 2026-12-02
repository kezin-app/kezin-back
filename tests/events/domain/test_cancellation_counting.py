"""Which cancellations go into the organizer's 90-day figure (BRQ-04 R9, A6, A10)."""

from datetime import timedelta

import pytest

from app.modules.events.domain.enums import ActorKind, EventState
from app.modules.events.domain.rules.author_actions import can_cancel
from app.modules.events.domain.rules.cancellation_counting import counts_as_cancellation
from tests.factories.events import NOW

START = NOW + timedelta(days=1)


def _counts(
    *,
    state: EventState = EventState.PUBLISHED,
    by: ActorKind = ActorKind.ORGANIZER,
    joined: int = 3,
    confirmed: int = 0,
    now_offset: timedelta = timedelta(0),
) -> bool:
    return counts_as_cancellation(
        state=state,
        cancelled_by=by,
        joined_count=joined,
        confirmed_count=confirmed,
        start_at=START,
        now=NOW + now_offset,
    )


def test_an_organizer_cancellation_with_people_joined_counts() -> None:
    assert _counts() is True


@pytest.mark.parametrize(
    "kwargs",
    [
        {"by": ActorKind.MODERATOR},
        {"by": ActorKind.SYSTEM},
        {"state": EventState.UNDER_REVIEW},
        {"joined": 0},
    ],
)
def test_moderator_system_review_and_empty_cancellations_never_count(
    kwargs: dict[str, object],
) -> None:
    assert _counts(**kwargs) is False  # type: ignore[arg-type]


def test_after_the_start_it_counts_only_when_a_participant_confirmed() -> None:
    after_start = timedelta(days=1, minutes=5)

    assert _counts(now_offset=after_start, confirmed=0) is False
    assert _counts(now_offset=after_start, confirmed=1) is True
    assert _counts(now_offset=-timedelta(hours=2), confirmed=0) is True


@pytest.mark.parametrize(
    ("state", "ever_published", "ended", "allowed"),
    [
        (EventState.PUBLISHED, True, False, True),
        (EventState.UNDER_REVIEW, False, False, True),
        (EventState.DRAFT, True, False, True),
        (EventState.DRAFT, False, False, False),
        (EventState.HIDDEN, True, False, False),
        (EventState.CANCELLED, True, False, False),
        (EventState.COMPLETED, True, False, False),
        (EventState.PUBLISHED, True, True, False),
    ],
)
def test_cancel_is_allowed_from_review_published_or_an_ever_published_draft_until_the_end(
    state: EventState, ever_published: bool, ended: bool, allowed: bool
) -> None:
    end_at = NOW - timedelta(minutes=1) if ended else NOW + timedelta(hours=3)

    assert (
        can_cancel(
            state=state,
            first_published_at=NOW if ever_published else None,
            end_at=end_at,
            now=NOW,
        )
        is allowed
    )
