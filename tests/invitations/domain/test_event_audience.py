from uuid import uuid4

import pytest

from app.modules.invitations.domain.rules.event_audience import may_see_for_sharing

ORGANIZER, USER = uuid4(), uuid4()


@pytest.mark.parametrize(
    ("event_type", "state", "is_member", "expected"),
    [
        ("public", "published", False, True),
        ("public", "hidden", False, False),
        ("private", "published", False, False),
        ("private", "published", True, True),
        ("private", "cancelled", True, False),
    ],
)
def test_a_non_organizer_shares_a_published_public_event_or_a_private_one_as_a_member(
    event_type: str, state: str, is_member: bool, expected: bool
) -> None:
    assert (
        may_see_for_sharing(
            event_type=event_type,
            event_state=state,
            organizer_id=ORGANIZER,
            user_id=USER,
            is_member=is_member,
        )
        is expected
    )


def test_the_organizer_shares_any_state() -> None:
    assert may_see_for_sharing(
        event_type="private",
        event_state="draft",
        organizer_id=ORGANIZER,
        user_id=ORGANIZER,
        is_member=False,
    )
