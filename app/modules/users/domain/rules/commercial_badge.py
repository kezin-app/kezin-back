"""Who may change the Commercial badge and how (BRQ-02 S7, R9, R10, A11; Decision Q-USERS-3).

A user turns the badge on or off for themselves, except that they cannot turn off a badge a
moderator set. A moderator sets the badge with `set_by = moderator` and clears it to no
setter, so the person may turn it on again by their own choice.
"""

from enum import StrEnum

from app.modules.users.domain.enums import CommercialSetBy


class ModeratorBadgeChange(StrEnum):
    SET = "set"
    CLEAR = "clear"


def is_user_clearing_refused(
    is_commercial: bool, set_by: CommercialSetBy | None, desired: bool
) -> bool:
    """Whether a user's request would turn off a badge that a moderator set."""
    return is_commercial and not desired and set_by is CommercialSetBy.MODERATOR


def moderator_badge_change(
    is_commercial: bool, set_by: CommercialSetBy | None, desired: bool
) -> ModeratorBadgeChange | None:
    """What a moderator's request changes, or `None` when the badge already is as requested.

    Setting a badge a user set themselves takes it over (`set_by` becomes the moderator).
    """
    if desired:
        if is_commercial and set_by is CommercialSetBy.MODERATOR:
            return None
        return ModeratorBadgeChange.SET
    return ModeratorBadgeChange.CLEAR if is_commercial else None
