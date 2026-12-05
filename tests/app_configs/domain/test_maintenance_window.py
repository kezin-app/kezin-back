from datetime import UTC, datetime, timedelta

import pytest

from app.modules.app_configs.domain.exceptions import MaintenanceWindowInvalidError
from app.modules.app_configs.domain.rules.maintenance_window import (
    MAX_WINDOW,
    VISIBLE_LEAD,
    check_maintenance_window,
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


NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("starts_at", "ends_at"),
    [
        (None, None),
        (NOW + timedelta(hours=2), NOW + timedelta(hours=4)),
        (NOW - timedelta(hours=1), NOW + timedelta(hours=1)),
        (NOW - timedelta(days=7) + timedelta(seconds=1), NOW + timedelta(seconds=1)),
        (NOW + timedelta(hours=1), NOW + timedelta(hours=1) + MAX_WINDOW),
        (NOW, NOW + timedelta(microseconds=1)),
    ],
)
def test_a_valid_window_or_a_cleared_one_passes(
    starts_at: datetime | None, ends_at: datetime | None
) -> None:
    check_maintenance_window(starts_at, ends_at, NOW)


@pytest.mark.parametrize(
    ("starts_at", "ends_at", "field_name"),
    [
        (None, NOW + timedelta(hours=4), "starts_at"),
        (NOW + timedelta(hours=2), None, "ends_at"),
        (NOW + timedelta(hours=4), NOW + timedelta(hours=4), "ends_at"),
        (NOW + timedelta(hours=4), NOW + timedelta(hours=2), "ends_at"),
        (NOW - timedelta(hours=2), NOW, "ends_at"),
        (NOW - timedelta(hours=2), NOW - timedelta(hours=1), "ends_at"),
        (
            NOW + timedelta(hours=1),
            NOW + timedelta(hours=1) + MAX_WINDOW + timedelta(microseconds=1),
            "ends_at",
        ),
    ],
)
def test_an_invalid_window_names_the_failing_field(
    starts_at: datetime | None, ends_at: datetime | None, field_name: str
) -> None:
    with pytest.raises(MaintenanceWindowInvalidError) as raised:
        check_maintenance_window(starts_at, ends_at, NOW)

    assert raised.value.code == "APP_CONFIG_MAINTENANCE_WINDOW_INVALID"
    assert raised.value.details == {
        "field_errors": [
            {"field_name": field_name, "message": "app_config_maintenance_window_invalid"}
        ]
    }
