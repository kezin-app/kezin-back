"""The time rules: confirmation window, release and late withdrawal (BRQ-05 R7, R8, R9, A8)."""

from datetime import UTC, datetime, timedelta

from app.modules.participations.domain.rules.confirmation_window import (
    confirmation_opens_at,
    is_late_withdrawal,
    release_allowed_from,
)

START = datetime(2026, 12, 10, 18, tzinfo=UTC)


def test_the_windows_open_before_start() -> None:
    assert confirmation_opens_at(START) == START - timedelta(hours=24)
    assert release_allowed_from(START) == START - timedelta(hours=2)


def test_leaving_earlier_than_two_hours_before_start_is_not_late() -> None:
    now = START - timedelta(hours=2, seconds=1)

    assert not is_late_withdrawal(now=now, start_at=START, last_material_change_at=None)


def test_leaving_within_two_hours_of_start_is_late() -> None:
    now = START - timedelta(hours=2)

    assert is_late_withdrawal(now=now, start_at=START, last_material_change_at=None)
    old_change = now - timedelta(hours=24, seconds=1)
    assert is_late_withdrawal(now=now, start_at=START, last_material_change_at=old_change)


def test_a_material_change_in_the_last_24_hours_exempts_the_withdrawal() -> None:
    now = START - timedelta(hours=1)

    assert not is_late_withdrawal(
        now=now, start_at=START, last_material_change_at=now - timedelta(hours=24)
    )
