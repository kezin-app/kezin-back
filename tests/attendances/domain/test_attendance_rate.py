import pytest

from app.modules.attendances.domain.rules.attendance_rate import (
    attendance_rate_percent,
    profile_attendance_rate_percent,
)


@pytest.mark.parametrize(
    ("records", "confirmations", "expected"),
    [
        (7, 10, 70),  # BRQ-06 AC11
        (80, 100, 80),  # BRQ-02 AC4
        (1, 3, 33),
        (2, 3, 67),
        (1, 8, 13),  # 12.5 rounds half up
        (0, 4, 0),
        (12, 10, 120),
    ],
)
def test_the_rate_is_records_over_confirmations_in_whole_percent(
    records: int, confirmations: int, expected: int
) -> None:
    assert attendance_rate_percent(records, confirmations) == expected


@pytest.mark.parametrize("confirmations", [0, None])
def test_no_confirmations_is_not_applicable(confirmations: int | None) -> None:
    assert attendance_rate_percent(5, confirmations) is None


def test_the_profile_rate_needs_three_recorded_events_held() -> None:
    assert profile_attendance_rate_percent(2, 16, 20) is None  # BRQ-02 AC3
    assert profile_attendance_rate_percent(3, 16, 20) == 80
    assert profile_attendance_rate_percent(10, 80, 100) == 80  # BRQ-02 AC4
    assert profile_attendance_rate_percent(3, 0, 0) is None
