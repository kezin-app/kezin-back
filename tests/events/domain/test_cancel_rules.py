"""When an author may cancel an event (BRQ-04 S3, S8; Decision Q-EVENTS-6). Whether a cancellation
counts in the 90-day figure is covered by `test_author_actions.py`."""

from datetime import timedelta

import pytest

from app.modules.events.domain.enums import EventState
from app.modules.events.domain.rules.author_actions import can_cancel
from tests.factories.events import NOW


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
