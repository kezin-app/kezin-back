"""The QR and check-off windows (BRQ-06 R2, R3, A7). Every caller compares them with one clock
read."""

from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Final

QR_OPENS_BEFORE_START: Final = timedelta(hours=1)
QR_CLOSES_AFTER_END: Final = timedelta(hours=2)
CHECK_OFF_CLOSES_AFTER_END: Final = timedelta(hours=24)


class QrState(StrEnum):
    NOT_YET_VALID = "not_yet_valid"
    ACTIVE = "active"
    EXPIRED = "expired"


class CheckOffPhase(StrEnum):
    BEFORE_START = "before_start"
    MARKING = "marking"
    CLOSED = "closed"


def qr_valid_from(start_at: datetime) -> datetime:
    return start_at.astimezone(UTC) - QR_OPENS_BEFORE_START


def qr_valid_to(end_at: datetime) -> datetime:
    return end_at.astimezone(UTC) + QR_CLOSES_AFTER_END


def qr_state(now: datetime, *, start_at: datetime, end_at: datetime) -> QrState:
    """The window is closed on both ends: [start - 1 h, end + 2 h] (R2)."""
    if now < qr_valid_from(start_at):
        return QrState.NOT_YET_VALID
    if now > qr_valid_to(end_at):
        return QrState.EXPIRED
    return QrState.ACTIVE


def check_off_opens_at(start_at: datetime) -> datetime:
    return start_at.astimezone(UTC)


def check_off_closes_at(end_at: datetime) -> datetime:
    return end_at.astimezone(UTC) + CHECK_OFF_CLOSES_AFTER_END


def check_off_phase(now: datetime, *, start_at: datetime, end_at: datetime) -> CheckOffPhase:
    """Marking is [start, end + 24 h); from end + 24 h the list is read-only (R3, A7)."""
    if now < check_off_opens_at(start_at):
        return CheckOffPhase.BEFORE_START
    if now < check_off_closes_at(end_at):
        return CheckOffPhase.MARKING
    return CheckOffPhase.CLOSED


def correction_opens_at(end_at: datetime) -> datetime:
    """Staff corrections start where the Organizer's check-off ends: end + 24 h (BRQ-13 A20)."""
    return check_off_closes_at(end_at)


def correction_open(now: datetime, *, end_at: datetime, evaluated: bool) -> bool:
    """Open from end + 24 h once the evaluation has stored the status and the confirmations
    snapshot (D-ATT-31); until then the event is still inside its window."""
    return evaluated and now >= correction_opens_at(end_at)
