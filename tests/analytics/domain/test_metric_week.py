from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from app.modules.analytics.domain.rules.metric_week import metric_week_start


@pytest.mark.parametrize(
    ("start_at", "expected"),
    [
        # Monday 00:00 Asia/Almaty is Sunday 19:00 UTC: it opens the new week.
        (datetime(2026, 11, 29, 19, 0, tzinfo=UTC), date(2026, 11, 30)),
        # One minute earlier is still Sunday in Almaty: the previous week.
        (datetime(2026, 11, 29, 18, 59, tzinfo=UTC), date(2026, 11, 23)),
        # Sunday 23:59 Almaty closes the week.
        (datetime(2026, 12, 6, 18, 59, tzinfo=UTC), date(2026, 11, 30)),
        (datetime(2026, 12, 1, 10, 0, tzinfo=UTC), date(2026, 11, 30)),
        # Across a year boundary: Thursday 2027-01-01 belongs to the week of Monday 2026-12-28.
        (datetime(2027, 1, 1, 12, 0, tzinfo=UTC), date(2026, 12, 28)),
        # Any offset is converted first.
        (datetime(2026, 12, 7, 1, 0, tzinfo=timezone(timedelta(hours=5))), date(2026, 12, 7)),
    ],
)
def test_week_starts_on_the_almaty_monday(start_at: datetime, expected: date) -> None:
    assert metric_week_start(start_at) == expected
    assert metric_week_start(start_at).weekday() == 0


def test_a_naive_time_is_refused() -> None:
    with pytest.raises(ValueError):
        metric_week_start(datetime(2026, 12, 1, 10, 0))
