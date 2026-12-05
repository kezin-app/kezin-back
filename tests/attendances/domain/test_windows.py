from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.modules.attendances.domain.rules.windows import (
    CheckOffPhase,
    QrState,
    check_off_closes_at,
    check_off_opens_at,
    check_off_phase,
    correction_open,
    correction_opens_at,
    qr_state,
    qr_valid_from,
    qr_valid_to,
)

START = datetime(2027, 3, 1, 15, 0, tzinfo=UTC)
END = START + timedelta(hours=2)


def test_the_qr_window_is_start_minus_one_hour_to_end_plus_two_hours() -> None:
    assert qr_valid_from(START) == START - timedelta(hours=1)
    assert qr_valid_to(END) == END + timedelta(hours=2)


@pytest.mark.parametrize(
    ("offset", "state"),
    [
        (-timedelta(hours=1, seconds=1), QrState.NOT_YET_VALID),
        (-timedelta(hours=1), QrState.ACTIVE),
        (timedelta(hours=4), QrState.ACTIVE),
        (timedelta(hours=4, seconds=1), QrState.EXPIRED),
    ],
)
def test_the_qr_state_includes_both_window_ends(offset: timedelta, state: QrState) -> None:
    assert qr_state(START + offset, start_at=START, end_at=END) is state


@pytest.mark.parametrize(
    ("offset", "phase"),
    [
        (-timedelta(seconds=1), CheckOffPhase.BEFORE_START),
        (timedelta(0), CheckOffPhase.MARKING),
        (timedelta(hours=26) - timedelta(seconds=1), CheckOffPhase.MARKING),
        (timedelta(hours=26), CheckOffPhase.CLOSED),
    ],
)
def test_marking_runs_from_start_until_end_plus_24_hours(
    offset: timedelta, phase: CheckOffPhase
) -> None:
    assert check_off_phase(START + offset, start_at=START, end_at=END) is phase
    assert check_off_opens_at(START) == START
    assert check_off_closes_at(END) == END + timedelta(hours=24)


def test_window_times_are_answered_in_utc() -> None:
    almaty = START.astimezone(ZoneInfo("Asia/Almaty"))

    assert qr_valid_from(almaty).tzinfo is UTC
    assert check_off_opens_at(almaty) == START


def test_staff_corrections_open_at_end_plus_24_hours_once_evaluated() -> None:
    end = datetime(2027, 3, 1, 17, 0, tzinfo=UTC)
    opens = correction_opens_at(end)
    assert opens == end + timedelta(hours=24)
    assert not correction_open(opens - timedelta(seconds=1), end_at=end, evaluated=True)
    assert correction_open(opens, end_at=end, evaluated=True)
    assert not correction_open(opens + timedelta(days=3), end_at=end, evaluated=False)
