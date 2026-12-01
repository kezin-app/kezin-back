from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.common.contracts.event_membership import (
    ConfirmationState,
    JoinAvailability,
    UserEventRelation,
    ViewerRelation,
)
from app.modules.events.application.mappers.event_page_mapper import (
    to_participation_counts,
    to_review_info,
    to_viewer_state,
)
from app.modules.events.domain.enums import EventState, ReviewReason
from tests.events.application.entity_support import event_entity


def _relation(kind: ViewerRelation, position: int | None = None) -> UserEventRelation:
    return UserEventRelation(uuid4(), kind, uuid4(), position, ConfirmationState.NONE)


@pytest.mark.parametrize(
    ("kind", "position", "status", "waitlist_position"),
    [
        (ViewerRelation.GOING, None, "going", None),
        (ViewerRelation.PENDING, None, "pending", None),
        (ViewerRelation.WAITLISTED, 4, None, 4),
        (ViewerRelation.NONE, None, None, None),
    ],
)
def test_a_waitlist_entry_has_a_position_and_no_participation_status(
    kind: ViewerRelation, position: int | None, status: str | None, waitlist_position: int | None
) -> None:
    state = to_viewer_state(
        relation=_relation(kind, position),
        is_saved=True,
        join_availability=JoinAvailability.REQUEST,
    )

    assert (state.participation_status, state.waitlist_position) == (status, waitlist_position)
    assert state.is_saved is True
    assert state.join_availability is JoinAvailability.REQUEST


def test_a_viewer_without_a_relation_is_not_in_the_event() -> None:
    state = to_viewer_state(relation=None, is_saved=False, join_availability=JoinAvailability.JOIN)

    assert (state.participation_status, state.waitlist_position) == (None, None)


def test_missing_counts_are_zero() -> None:
    counts = to_participation_counts(None)

    assert (counts.confirmed_count, counts.pending_count, counts.waitlist_count) == (0, 0, 0)


def test_the_review_info_needs_a_review_state_and_all_three_facts() -> None:
    requested = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    reviewed = event_entity(
        state=EventState.UNDER_REVIEW,
        review_reasons=(ReviewReason.PILOT, ReviewReason.TWO_PERSON),
        review_requested_at=requested,
        review_due_at=requested.replace(day=2),
    )

    info = to_review_info(reviewed)

    assert info is not None
    assert info.reasons == (ReviewReason.PILOT, ReviewReason.TWO_PERSON)
    assert info.due_at == requested.replace(day=2)
    assert to_review_info(event_entity(state=EventState.PUBLISHED)) is None
    assert to_review_info(event_entity(state=EventState.UNDER_REVIEW)) is None
