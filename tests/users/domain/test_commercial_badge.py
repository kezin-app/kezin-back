import pytest

from app.modules.users.domain.enums import CommercialSetBy
from app.modules.users.domain.rules.commercial_badge import (
    ModeratorBadgeChange,
    is_user_clearing_refused,
    moderator_badge_change,
)

USER, MODERATOR = CommercialSetBy.USER, CommercialSetBy.MODERATOR


@pytest.mark.parametrize(
    ("is_commercial", "set_by", "desired", "refused"),
    [
        (True, MODERATOR, False, True),
        (True, USER, False, False),
        (False, None, True, False),
        (True, MODERATOR, True, False),
    ],
)
def test_a_user_cannot_turn_off_a_badge_a_moderator_set(
    is_commercial: bool, set_by: CommercialSetBy | None, desired: bool, refused: bool
) -> None:
    assert is_user_clearing_refused(is_commercial, set_by, desired) is refused


@pytest.mark.parametrize(
    ("is_commercial", "set_by", "desired", "change"),
    [
        (False, None, True, ModeratorBadgeChange.SET),
        (True, USER, True, ModeratorBadgeChange.SET),
        (True, MODERATOR, True, None),
        (True, USER, False, ModeratorBadgeChange.CLEAR),
        (True, MODERATOR, False, ModeratorBadgeChange.CLEAR),
        (False, None, False, None),
    ],
)
def test_what_a_moderator_request_changes(
    is_commercial: bool,
    set_by: CommercialSetBy | None,
    desired: bool,
    change: ModeratorBadgeChange | None,
) -> None:
    assert moderator_badge_change(is_commercial, set_by, desired) is change
