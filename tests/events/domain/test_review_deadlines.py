"""The review target counts two hours only inside 09:00-23:00 Asia/Almaty; the maximum is 24 h
(BRQ-04 R10, A13; Decision D-E14-6)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.modules.events.domain.rules.review_deadlines import review_due_at, review_target_due_at

ALMATY_OFFSET = timedelta(hours=5)


def _almaty(hour: int, minute: int = 0, day: int = 10) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC) - ALMATY_OFFSET


@pytest.mark.parametrize(
    ("requested", "target"),
    [
        (_almaty(12), _almaty(14)),
        (_almaty(21), _almaty(23)),
        (_almaty(22), _almaty(9, day=11) + timedelta(hours=1)),
        (_almaty(23, 30), _almaty(11, day=11)),
        (_almaty(3), _almaty(11)),
        (_almaty(8, 59), _almaty(11)),
    ],
)
def test_two_hours_are_counted_only_inside_the_working_window(
    requested: datetime, target: datetime
) -> None:
    assert review_target_due_at(requested) == target


def test_the_maximum_is_twenty_four_hours_after_the_request() -> None:
    requested = _almaty(23, 30)

    assert review_due_at(requested) - requested == timedelta(hours=24)
