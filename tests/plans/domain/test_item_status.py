"""Statuses, check-off and next action of one item (BRQ-08 S1, A10, R1, R2, AC1, AC10, AC13;
Q-PLANS-2; D-18; D-PLN-62..46)."""

from datetime import timedelta

import pytest

from app.common.contracts.attendance_records import RecordingStatus
from app.common.contracts.event_membership import ConfirmationState, ViewerRelation
from app.modules.plans.domain.enums import (
    PlanItemRelation,
    PlanItemRole,
    PlanNextAction,
    PlanOrganizerCheckOff,
    PlanParticipationStatus,
    PlanSection,
)
from app.modules.plans.domain.rules.item_status import (
    is_going,
    may_open_chat,
    organizer_check_off,
    organizer_next_action,
    participant_next_action,
    past_participant_status,
    upcoming_participant_status,
)
from tests.plans.fakes import NOW

HOUR = timedelta(hours=1)


def test_the_live_relation_wins_and_the_stored_one_is_the_fallback() -> None:
    going, waitlisted = PlanItemRelation.GOING, PlanItemRelation.WAITLISTED
    assert upcoming_participant_status(waitlisted, ViewerRelation.GOING) is (
        PlanParticipationStatus.GOING
    )
    assert upcoming_participant_status(going, ViewerRelation.NONE) is (
        PlanParticipationStatus.GOING
    )
    assert upcoming_participant_status(PlanItemRelation.PENDING, None) is (
        PlanParticipationStatus.PENDING
    )


@pytest.mark.parametrize(
    ("recording", "record", "expected"),
    [
        (RecordingStatus.RECORDED, True, PlanParticipationStatus.ATTENDED),
        (RecordingStatus.PENDING, True, PlanParticipationStatus.ATTENDED),
        (RecordingStatus.RECORDED, False, PlanParticipationStatus.MISSED),
        (RecordingStatus.PENDING, False, PlanParticipationStatus.UNRECORDED),
        (RecordingStatus.NOT_RECORDED, False, PlanParticipationStatus.UNRECORDED),
        (None, False, PlanParticipationStatus.UNRECORDED),
    ],
)
def test_past_participant_status(
    recording: RecordingStatus | None, record: bool, expected: PlanParticipationStatus
) -> None:
    assert past_participant_status(recording, record) is expected


def test_organizer_check_off_follows_the_recording_status_of_a_published_event() -> None:
    assert organizer_check_off("completed", RecordingStatus.RECORDED) is (
        PlanOrganizerCheckOff.RECORDED
    )
    assert organizer_check_off("completed", RecordingStatus.NOT_RECORDED) is (
        PlanOrganizerCheckOff.NOT_RECORDED
    )
    assert organizer_check_off("published", RecordingStatus.PENDING) is (
        PlanOrganizerCheckOff.CHECK_OFF_OPEN
    )
    assert organizer_check_off("cancelled", RecordingStatus.PENDING) is None


@pytest.mark.parametrize(
    ("offset", "expected"),
    [
        (-2 * HOUR, PlanNextAction.NONE),  # start in 2 h
        (-HOUR, PlanNextAction.SHOW_QR),  # start - 1 h
        (timedelta(0), PlanNextAction.CHECK_OFF),  # start: check_off wins
        (26 * HOUR - timedelta(seconds=1), PlanNextAction.CHECK_OFF),
        (26 * HOUR, PlanNextAction.NONE),  # end + 24 h closes the check-off
    ],
)
def test_organizer_next_action(offset: timedelta, expected: PlanNextAction) -> None:
    start = NOW - offset
    action = organizer_next_action(
        NOW,
        state="published",
        start_at=start,
        end_at=start + 2 * HOUR,
    )
    assert action is expected


def test_organizer_has_no_action_on_an_event_that_is_not_published() -> None:
    assert (
        organizer_next_action(NOW, state="cancelled", start_at=NOW, end_at=NOW + HOUR)
        is PlanNextAction.NONE
    )


def _participant(
    start_offset: timedelta,
    *,
    confirmation: ConfirmationState | None = ConfirmationState.NONE,
    record: bool = False,
    going: bool = True,
    state: str = "published",
) -> PlanNextAction:
    start = NOW + start_offset
    return participant_next_action(
        NOW,
        state=state,  # type: ignore[arg-type]
        start_at=start,
        end_at=start + 2 * HOUR,
        is_going=going,
        confirmation=confirmation,
        has_own_record=record,
    )


def test_participant_next_action() -> None:
    assert _participant(25 * HOUR) is PlanNextAction.NONE  # before the confirmation window
    assert _participant(24 * HOUR) is PlanNextAction.CONFIRM_ATTENDANCE
    assert _participant(10 * HOUR, confirmation=ConfirmationState.RESET) is (
        PlanNextAction.CONFIRM_ATTENDANCE
    )
    assert _participant(10 * HOUR, confirmation=ConfirmationState.CONFIRMED) is (
        PlanNextAction.NONE
    )
    assert _participant(HOUR) is PlanNextAction.SCAN_QR  # scan_qr wins over confirm
    assert _participant(-HOUR, record=True) is PlanNextAction.NONE
    assert _participant(-4 * HOUR) is PlanNextAction.SCAN_QR  # end + 2 h is still inside
    assert _participant(-4 * HOUR - timedelta(seconds=1)) is PlanNextAction.NONE
    assert _participant(HOUR, going=False) is PlanNextAction.NONE
    assert _participant(HOUR, state="hidden") is PlanNextAction.NONE


def test_chat_entry_eligibility() -> None:
    assert may_open_chat(is_organizer=True, is_going=False, state="cancelled")
    assert may_open_chat(is_organizer=False, is_going=True, state="completed")
    assert not may_open_chat(is_organizer=False, is_going=False, state="published")
    assert not may_open_chat(is_organizer=True, is_going=False, state="under_review")
    assert not may_open_chat(is_organizer=True, is_going=False, state="draft")


def test_the_window_copies_match_their_owners() -> None:
    """Plans copies the owners' windows (D-PLN-63); this pins them together."""
    from app.modules.attendances.domain.rules import windows
    from app.modules.participations.domain.rules import confirmation_window
    from app.modules.plans.domain.rules import item_status

    assert item_status.CONFIRMATION_OPENS_BEFORE_START == (
        confirmation_window.CONFIRMATION_OPENS_BEFORE_START
    )
    assert item_status.QR_OPENS_BEFORE_START == windows.QR_OPENS_BEFORE_START
    assert item_status.QR_CLOSES_AFTER_END == windows.QR_CLOSES_AFTER_END
    assert item_status.CHECK_OFF_CLOSES_AFTER_END == windows.CHECK_OFF_CLOSES_AFTER_END


@pytest.mark.parametrize(
    ("role", "section", "stored", "live", "expected"),
    [
        ("participant", "upcoming", "going", ViewerRelation.GOING, True),
        ("participant", "upcoming", "going", ViewerRelation.NONE, False),
        ("participant", "upcoming", "waitlisted", ViewerRelation.GOING, True),
        ("participant", "upcoming", "going", None, True),
        ("participant", "upcoming", "waitlisted", None, False),
        ("participant", "past", "going", ViewerRelation.NONE, True),
        ("participant", "past", "waitlisted", None, False),
        ("organizer", "upcoming", "organizing", None, False),
    ],
)
def test_is_going_follows_the_live_relation_upcoming_and_the_stored_one_past(
    role: str, section: str, stored: str, live: ViewerRelation | None, expected: bool
) -> None:
    """Shared by the list and the badge (D-PLN-61, D-PLN-62, D-PLN-70)."""
    assert (
        is_going(
            role=PlanItemRole(role),
            section=PlanSection(section),
            stored=PlanItemRelation(stored),
            live=live,
        )
        is expected
    )
