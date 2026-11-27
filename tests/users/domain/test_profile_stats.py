from datetime import UTC, datetime

import pytest

from app.modules.users.domain.rules.profile_stats import (
    has_reputation,
    months_on_platform,
    shown_attendance_rate,
)


@pytest.mark.parametrize(
    ("created_at", "now", "months"),
    [
        (datetime(2026, 1, 15, 6, tzinfo=UTC), datetime(2026, 1, 20, 6, tzinfo=UTC), 0),
        (datetime(2026, 1, 15, 6, tzinfo=UTC), datetime(2026, 2, 14, 6, tzinfo=UTC), 0),
        (datetime(2026, 1, 15, 6, tzinfo=UTC), datetime(2026, 2, 15, 6, tzinfo=UTC), 1),
        (datetime(2026, 1, 31, 6, tzinfo=UTC), datetime(2026, 2, 28, 6, tzinfo=UTC), 0),
        (datetime(2025, 11, 27, 6, tzinfo=UTC), datetime(2026, 11, 27, 6, tzinfo=UTC), 12),
        (datetime(2026, 3, 1, 6, tzinfo=UTC), datetime(2026, 2, 1, 6, tzinfo=UTC), 0),
    ],
)
def test_months_on_platform_counts_whole_months(
    created_at: datetime, now: datetime, months: int
) -> None:
    assert months_on_platform(created_at, now) == months


def test_months_are_counted_on_asia_almaty_dates() -> None:
    registered = datetime(2026, 1, 14, 20, tzinfo=UTC)

    assert months_on_platform(registered, datetime(2026, 2, 14, 20, tzinfo=UTC)) == 1
    assert months_on_platform(registered, datetime(2026, 2, 14, 18, tzinfo=UTC)) == 0


def test_reputation_needs_one_recorded_event_held() -> None:
    assert has_reputation(0) is False
    assert has_reputation(1) is True


@pytest.mark.parametrize(
    ("recorded", "rate", "shown"), [(0, None, None), (2, 90, None), (3, 90, 90), (10, None, None)]
)
def test_the_attendance_rate_is_shown_from_three_recorded_events(
    recorded: int, rate: int | None, shown: int | None
) -> None:
    assert shown_attendance_rate(recorded, rate) == shown
