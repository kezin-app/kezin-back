from datetime import UTC, datetime, timedelta

import pytest

from app.modules.app_configs.domain.rules.maintenance_window import (
    MAX_WINDOW,
    VISIBLE_LEAD,
    visible_maintenance,
)

START = datetime(2026, 12, 10, 20, 0, tzinfo=UTC)
END = START + timedelta(hours=3)


def test_the_constants_are_24_hours_and_7_days() -> None:
    assert VISIBLE_LEAD == timedelta(hours=24)
    assert MAX_WINDOW == timedelta(days=7)


def test_no_window_is_never_visible() -> None:
    assert visible_maintenance(None, None, START) is None


@pytest.mark.parametrize(
    ("now", "visible", "active"),
    [
        (START - timedelta(hours=24, seconds=1), False, False),
        (START - timedelta(hours=24), True, False),
        (START - timedelta(minutes=1), True, False),
        (START, True, True),
        (END - timedelta(seconds=1), True, True),
        (END, False, False),
        (END + timedelta(days=1), False, False),
    ],
)
def test_the_window_is_visible_from_24_hours_before_its_start_until_its_end(
    now: datetime, visible: bool, active: bool
) -> None:
    result = visible_maintenance(START, END, now)

    assert (result is not None) is visible
    if result is not None:
        assert (result.starts_at, result.ends_at, result.is_active) == (START, END, active)
