"""Which moderation actions still fit an event (BRQ-04 A11, A13; adversary F8) and what reverts."""

from datetime import timedelta

import pytest

from app.modules.events.domain.enums import EventState
from app.modules.events.domain.rules.moderation_actions import (
    ModerationActionType,
    RejectionReason,
    can_revert,
    check_moderation_action,
    moderation_action_type,
)
from tests.factories.events import NOW

A = ModerationActionType
S = EventState


def _check(
    action: ModerationActionType,
    state: EventState,
    *,
    ever_published: bool = False,
    round_: int = 1,
    expected_state: str | None = None,
    expected_round: int | None = None,
) -> RejectionReason | None:
    return check_moderation_action(
        action,
        state=state,
        first_published_at=NOW if ever_published else None,
        review_round=round_,
        expected_state=expected_state,
        expected_round=expected_round,
    )


@pytest.mark.parametrize(
    ("action", "state", "ever_published"),
    [
        (A.APPROVE_EVENT, S.UNDER_REVIEW, False),
        (A.DECLINE_EVENT, S.UNDER_REVIEW, True),
        (A.UNPUBLISH_EVENT, S.PUBLISHED, True),
        (A.HIDE_CONTENT, S.PUBLISHED, True),
        (A.REMOVE_CONTENT, S.PUBLISHED, True),
        (A.CANCEL_EVENT, S.PUBLISHED, True),
        (A.CANCEL_EVENT, S.UNDER_REVIEW, False),
        (A.CANCEL_EVENT, S.DRAFT, True),
    ],
)
def test_an_action_applies_from_its_start_states(
    action: ModerationActionType, state: EventState, ever_published: bool
) -> None:
    assert _check(action, state, ever_published=ever_published) is None


def test_the_expected_state_and_round_must_match() -> None:
    assert (
        _check(
            A.APPROVE_EVENT,
            S.UNDER_REVIEW,
            round_=2,
            expected_state="under_review",
            expected_round=2,
        )
        is None
    )
    assert (
        _check(
            A.APPROVE_EVENT,
            S.UNDER_REVIEW,
            round_=2,
            expected_state="under_review",
            expected_round=1,
        )
        is RejectionReason.REVIEW_ROUND_CHANGED
    )
    assert (
        _check(A.DECLINE_EVENT, S.PUBLISHED, expected_state="under_review", expected_round=1)
        is RejectionReason.STATE_CHANGED
    )


def test_an_action_whose_result_the_event_already_has_is_already_applied() -> None:
    assert (
        _check(A.APPROVE_EVENT, S.PUBLISHED, expected_state="under_review")
        is RejectionReason.ALREADY_APPLIED
    )
    assert _check(A.HIDE_CONTENT, S.HIDDEN) is RejectionReason.ALREADY_APPLIED
    assert _check(A.CANCEL_EVENT, S.CANCELLED) is RejectionReason.ALREADY_APPLIED
    assert (
        _check(A.UNPUBLISH_EVENT, S.DRAFT, ever_published=True) is RejectionReason.ALREADY_APPLIED
    )


def test_a_returned_draft_that_was_never_published_cannot_be_cancelled_by_an_action() -> None:
    assert _check(A.CANCEL_EVENT, S.DRAFT) is RejectionReason.STATE_CHANGED
    assert _check(A.APPROVE_EVENT, S.CANCELLED) is RejectionReason.STATE_CHANGED


def test_unknown_action_types_are_not_event_actions() -> None:
    assert moderation_action_type("warn") is None
    assert moderation_action_type("hide_content") is A.HIDE_CONTENT


@pytest.mark.parametrize(
    ("reverted", "state", "by_account_status", "expected"),
    [
        (A.HIDE_CONTENT, S.HIDDEN, False, True),
        (A.REMOVE_CONTENT, S.HIDDEN, False, True),
        (A.HIDE_CONTENT, S.CANCELLED, False, False),
        (A.HIDE_CONTENT, S.PUBLISHED, False, False),
        (A.UNPUBLISH_EVENT, S.DRAFT, False, True),
        (A.UNPUBLISH_EVENT, S.DRAFT, True, False),
        (A.UNPUBLISH_EVENT, S.CANCELLED, False, False),
        (A.DECLINE_EVENT, S.DRAFT, False, False),
        (A.CANCEL_EVENT, S.CANCELLED, False, False),
    ],
)
def test_only_hide_remove_and_unpublish_revert_and_never_a_cancelled_event(
    reverted: ModerationActionType, state: EventState, by_account_status: bool, expected: bool
) -> None:
    assert (
        can_revert(
            reverted,
            state=state,
            first_published_at=NOW + timedelta(0),
            unpublished_by_account_status=by_account_status,
        )
        is expected
    )
