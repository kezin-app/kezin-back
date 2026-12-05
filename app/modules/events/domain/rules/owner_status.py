"""What an organizer's account status change does to their events (`_lifecycle.md` T13;
BRQ-13 A6, A7, A10, AC7; Decision Q-EVENTS-15)."""

from enum import StrEnum
from typing import Final

from app.modules.events.domain.enums import EventState

_RESTRICTED_STATUSES: Final = frozenset({"suspended", "banned"})
_REVERTED_CAUSE: Final = "moderation_reverted"
SELF_LEAVE: Final = "self"

UNPUBLISHED_STATES: Final = (EventState.PUBLISHED, EventState.UNDER_REVIEW)


class OwnerStatusEffect(StrEnum):
    UNPUBLISH = "unpublish"
    RESUME = "resume"
    NONE = "none"


def owner_status_effect(*, status: str, previous_status: str, cause: str) -> OwnerStatusEffect:
    """Suspended or banned: unpublish. Back to active from a suspension or a ban because the
    moderation was reverted: resume. Back to active because it simply ended: the events stay
    returned drafts. Every other pair (deletion_requested included) changes nothing here."""
    if status in _RESTRICTED_STATUSES:
        return OwnerStatusEffect.UNPUBLISH
    if status == "active" and previous_status in _RESTRICTED_STATUSES and cause == _REVERTED_CAUSE:
        return OwnerStatusEffect.RESUME
    return OwnerStatusEffect.NONE


def counts_leave_after_change(
    *, end_reason: str, was_confirmed: bool, after_organizer_change: bool
) -> bool:
    """A8 counts confirmed participants who left on their own after a material change."""
    return end_reason == SELF_LEAVE and was_confirmed and after_organizer_change
