from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from typing import Final

from app.modules.events.domain.enums import EventState


class ModerationActionType(StrEnum):
    """The `reports` action types that act on an event (`_events.md`)."""

    APPROVE_EVENT = "approve_event"
    DECLINE_EVENT = "decline_event"
    UNPUBLISH_EVENT = "unpublish_event"
    CANCEL_EVENT = "cancel_event"
    HIDE_CONTENT = "hide_content"
    REMOVE_CONTENT = "remove_content"


class RejectionReason(StrEnum):
    STATE_CHANGED = "state_changed"
    REVIEW_ROUND_CHANGED = "review_round_changed"
    ALREADY_APPLIED = "already_applied"


# The state each action ends in and the states it may start from (`_lifecycle.md` T3, T5, T6, T8).
RESULT_STATE: Final[Mapping[ModerationActionType, EventState]] = {
    ModerationActionType.APPROVE_EVENT: EventState.PUBLISHED,
    ModerationActionType.DECLINE_EVENT: EventState.DRAFT,
    ModerationActionType.UNPUBLISH_EVENT: EventState.DRAFT,
    ModerationActionType.CANCEL_EVENT: EventState.CANCELLED,
    ModerationActionType.HIDE_CONTENT: EventState.HIDDEN,
    ModerationActionType.REMOVE_CONTENT: EventState.HIDDEN,
}
START_STATES: Final[Mapping[ModerationActionType, frozenset[EventState]]] = {
    ModerationActionType.APPROVE_EVENT: frozenset({EventState.UNDER_REVIEW}),
    ModerationActionType.DECLINE_EVENT: frozenset({EventState.UNDER_REVIEW}),
    ModerationActionType.UNPUBLISH_EVENT: frozenset({EventState.PUBLISHED}),
    ModerationActionType.CANCEL_EVENT: frozenset(
        {EventState.PUBLISHED, EventState.UNDER_REVIEW, EventState.DRAFT}
    ),
    ModerationActionType.HIDE_CONTENT: frozenset({EventState.PUBLISHED}),
    ModerationActionType.REMOVE_CONTENT: frozenset({EventState.PUBLISHED}),
}
# Actions whose effect reverts when a `restore` or an upheld appeal reaches the event.
REVERTIBLE: Final = frozenset(
    {
        ModerationActionType.UNPUBLISH_EVENT,
        ModerationActionType.HIDE_CONTENT,
        ModerationActionType.REMOVE_CONTENT,
    }
)


def moderation_action_type(value: str) -> ModerationActionType | None:
    try:
        return ModerationActionType(value)
    except ValueError:
        return None


def check_moderation_action(
    action: ModerationActionType,
    *,
    state: EventState,
    first_published_at: datetime | None,
    review_round: int,
    expected_state: str | None,
    expected_round: int | None,
) -> RejectionReason | None:
    """Why an action no longer fits the event, or None when it applies (BRQ-04 A11, A13;
    adversary F8). The state is judged first, then the review round. An action whose result the
    event already has is `already_applied`, which makes a repeated or raced action harmless."""
    from_states = START_STATES[action]
    fits_state = state in from_states and (
        state is not EventState.DRAFT or first_published_at is not None
    )
    if (expected_state is not None and state.value != expected_state) or not fits_state:
        return (
            RejectionReason.ALREADY_APPLIED
            if state is RESULT_STATE[action]
            else RejectionReason.STATE_CHANGED
        )
    if expected_round is not None and review_round != expected_round:
        return RejectionReason.REVIEW_ROUND_CHANGED
    return None


def can_revert(
    reverted: ModerationActionType,
    *,
    state: EventState,
    first_published_at: datetime | None,
    unpublished_by_account_status: bool,
) -> bool:
    """A hide or removal reverts from `hidden`; an unpublish from an ever-published draft that
    the owner's account status did not return (BRQ-13 A10). A cancelled event never resumes."""
    if reverted not in REVERTIBLE:
        return False
    if reverted is ModerationActionType.UNPUBLISH_EVENT:
        return (
            state is EventState.DRAFT
            and first_published_at is not None
            and not unpublished_by_account_status
        )
    return state is EventState.HIDDEN
