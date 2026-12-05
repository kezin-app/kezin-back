"""The live statuses of one My events item, decided from the values the ports return for the
page (BRQ-08 S1 steps 1-3, A10, R1, R2, AC1, AC2, AC10, AC13; Q-PLANS-2; D-18).

Window constants mirror the owners' rules (participations `confirmation_window.py`, attendances
`windows.py`); modules never import each other, so plans keeps its own copy (D-PLN-63).
"""

from datetime import datetime, timedelta
from typing import Final, Literal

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

EventState = Literal["draft", "under_review", "published", "hidden", "cancelled", "completed"]

CONFIRMATION_OPENS_BEFORE_START: Final = timedelta(hours=24)
QR_OPENS_BEFORE_START: Final = timedelta(hours=1)
QR_CLOSES_AFTER_END: Final = timedelta(hours=2)
CHECK_OFF_CLOSES_AFTER_END: Final = timedelta(hours=24)

_CHAT_STATES: Final = frozenset({"published", "completed", "cancelled"})
_ORGANIZED_STATES: Final = frozenset({"published", "completed"})

_LIVE_STATUS: Final = {
    ViewerRelation.GOING: PlanParticipationStatus.GOING,
    ViewerRelation.WAITLISTED: PlanParticipationStatus.WAITLISTED,
    ViewerRelation.PENDING: PlanParticipationStatus.PENDING,
}
_STORED_STATUS: Final = {
    PlanItemRelation.GOING: PlanParticipationStatus.GOING,
    PlanItemRelation.WAITLISTED: PlanParticipationStatus.WAITLISTED,
    PlanItemRelation.PENDING: PlanParticipationStatus.PENDING,
}


def upcoming_participant_status(
    stored: PlanItemRelation, live: ViewerRelation | None
) -> PlanParticipationStatus:
    """The live relation wins; when participations reports none (the projection has not yet
    applied a leave or a close), the stored relation is shown while the item lasts, but the
    caller treats it as not going: no chat entry, no action (D-PLN-62)."""
    if live is not None and live in _LIVE_STATUS:
        return _LIVE_STATUS[live]
    return _STORED_STATUS.get(stored, PlanParticipationStatus.GOING)


def past_participant_status(
    recording: RecordingStatus | None, has_own_record: bool
) -> PlanParticipationStatus:
    """Attended with an own record; missed only on a recorded event (shown to the caller alone,
    R1); a pending or not recorded event is unrecorded (Q-PLANS-2)."""
    if has_own_record:
        return PlanParticipationStatus.ATTENDED
    if recording is RecordingStatus.RECORDED:
        return PlanParticipationStatus.MISSED
    return PlanParticipationStatus.UNRECORDED


def organizer_check_off(
    state: EventState, recording: RecordingStatus | None
) -> PlanOrganizerCheckOff | None:
    """Past organizer item: «Отметить, кто был» while the event is pending (until the evaluation
    at end + 24 h), then recorded or not recorded (R2, AC10). None for an event that never took
    place as published (cancelled, draft, under review, hidden) (D-PLN-64)."""
    if state not in _ORGANIZED_STATES:
        return None
    if recording is RecordingStatus.RECORDED:
        return PlanOrganizerCheckOff.RECORDED
    if recording is RecordingStatus.NOT_RECORDED:
        return PlanOrganizerCheckOff.NOT_RECORDED
    return PlanOrganizerCheckOff.CHECK_OFF_OPEN


def organizer_next_action(
    now: datetime, *, state: EventState, start_at: datetime, end_at: datetime
) -> PlanNextAction:
    """check_off in [start, end + 24 h) over show_qr in [start - 1 h, end + 2 h] (D-18). As
    check_off covers the QR window from the start, show_qr is offered in [start - 1 h, start)
    only; the event page still opens the QR (D-PLN-63). Only for a published event."""
    if state != "published":
        return PlanNextAction.NONE
    if start_at <= now < end_at + CHECK_OFF_CLOSES_AFTER_END:
        return PlanNextAction.CHECK_OFF
    if start_at - QR_OPENS_BEFORE_START <= now <= end_at + QR_CLOSES_AFTER_END:
        return PlanNextAction.SHOW_QR
    return PlanNextAction.NONE


def participant_next_action(
    now: datetime,
    *,
    state: EventState,
    start_at: datetime,
    end_at: datetime,
    is_going: bool,
    confirmation: ConfirmationState | None,
    has_own_record: bool,
) -> PlanNextAction:
    """scan_qr in the QR window without a record over confirm_attendance in the confirmation
    window [start - 24 h, start) with no or a reset confirmation (D-18); only for a going
    participant of a published event (D-PLN-63)."""
    if state != "published" or not is_going:
        return PlanNextAction.NONE
    if not has_own_record and (
        start_at - QR_OPENS_BEFORE_START <= now <= end_at + QR_CLOSES_AFTER_END
    ):
        return PlanNextAction.SCAN_QR
    if confirmation in (None, ConfirmationState.NONE, ConfirmationState.RESET) and (
        start_at - CONFIRMATION_OPENS_BEFORE_START <= now < start_at
    ):
        return PlanNextAction.CONFIRM_ATTENDANCE
    return PlanNextAction.NONE


def is_going(
    *,
    role: PlanItemRole,
    section: PlanSection,
    stored: PlanItemRelation,
    live: ViewerRelation | None,
) -> bool:
    """Whether a participant item counts as going for its chat entry and actions. Past: the
    stored relation (past lists going participations only, D-PLN-61). Upcoming: participations
    is the source; a live `none` (left, removed) is not going whatever the projection still
    holds, and only a relation missing from the reader's answer falls back to the stored one
    (D-PLN-62). An organizer item is never going."""
    if role is not PlanItemRole.PARTICIPANT:
        return False
    if section is PlanSection.PAST or live is None:
        return stored is PlanItemRelation.GOING
    return live is ViewerRelation.GOING


def may_open_chat(*, is_organizer: bool, is_going: bool, state: EventState) -> bool:
    """The chat entry is for the Organizer or a going participant of a published, completed or
    cancelled event; never for waitlisted or pending (S1 step 3, A10, AC13; D-PLN-66)."""
    if state not in _CHAT_STATES:
        return False
    return is_organizer or is_going
