from datetime import UTC, datetime, timedelta

import pytest

from app.modules.auth.domain.rules.staff_credentials import (
    SETUP_TOKEN_TTL,
    normalize_staff_email,
    staff_account_state,
)
from tests.auth.fakes import staff_credentials

NOW = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)


def test_setup_link_lives_72_hours() -> None:
    assert SETUP_TOKEN_TTL == timedelta(hours=72)


def test_email_is_trimmed_and_lower_cased() -> None:
    assert normalize_staff_email("  Mixed.Case@Example.COM ") == "mixed.case@example.com"


@pytest.mark.parametrize(
    ("changes", "state"),
    [
        ({}, "active"),
        ({"password_hash": None}, "invited"),
        ({"password_hash": None, "setup_token_hash": "a" * 64}, "invited"),
        ({"locked_until": NOW + timedelta(minutes=1)}, "locked"),
        ({"locked_until": NOW}, "active"),
        ({"locked_until": NOW - timedelta(minutes=1)}, "active"),
        ({"disabled_at": NOW - timedelta(days=1)}, "disabled"),
        ({"disabled_at": NOW, "locked_until": NOW + timedelta(hours=1)}, "disabled"),
        ({"password_hash": None, "locked_until": NOW + timedelta(hours=1)}, "locked"),
        ({"password_hash": None, "disabled_at": NOW}, "disabled"),
    ],
)
def test_account_state_is_derived_in_the_documented_order(
    changes: dict[str, object], state: str
) -> None:
    assert staff_account_state(staff_credentials(**changes), NOW) == state  # type: ignore[arg-type]
