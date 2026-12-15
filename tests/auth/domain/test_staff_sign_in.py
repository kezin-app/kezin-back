from datetime import UTC, datetime, timedelta

import pytest

from app.modules.auth.domain.rules.staff_sign_in import (
    LOCK_DURATION,
    MAX_FAILED_ATTEMPTS,
    STAFF_ACCESS_TOKEN_MINUTES,
    STAFF_IDLE_TTL,
    active_lock_end,
    after_failed_attempt,
    idle_expires_at,
    is_acceptable_password,
    is_idle,
    normalize_common_password,
    password_fits_bcrypt,
)
from tests.auth.fakes import staff_credentials

NOW = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)


def test_the_contract_numbers() -> None:
    assert MAX_FAILED_ATTEMPTS == 5
    assert LOCK_DURATION == timedelta(minutes=15)
    assert STAFF_IDLE_TTL == timedelta(minutes=30)
    assert STAFF_ACCESS_TOKEN_MINUTES == 5


@pytest.mark.parametrize("attempts", [0, 1, 2, 3])
def test_a_failure_before_the_fifth_only_counts(attempts: int) -> None:
    outcome = after_failed_attempt(staff_credentials(failed_attempts=attempts), NOW)

    assert outcome.failed_attempts == attempts + 1
    assert outcome.locked_until is None


@pytest.mark.parametrize("attempts", [4, 5, 9])
def test_the_fifth_failure_locks_for_15_minutes_and_resets_the_counter(attempts: int) -> None:
    outcome = after_failed_attempt(staff_credentials(failed_attempts=attempts), NOW)

    assert outcome.failed_attempts == 0
    assert outcome.locked_until == NOW + timedelta(minutes=15)


def test_a_lock_is_active_until_its_end() -> None:
    assert active_lock_end(staff_credentials(locked_until=NOW + timedelta(seconds=1)), NOW) == (
        NOW + timedelta(seconds=1)
    )
    assert active_lock_end(staff_credentials(locked_until=NOW), NOW) is None
    assert active_lock_end(staff_credentials(), NOW) is None


@pytest.mark.parametrize(
    ("password", "is_common", "acceptable"),
    [
        ("tr4-mnv8-qzk", False, True),
        ("tr4-mnv8-qz", False, False),
        ("é1ü2ö3ä4å5ñ6ç7" * 3, False, True),
        ("é" * 36 + "a", False, False),
        ("correct-mountain-river-7", False, True),
        ("correct-mountain-river-7", True, False),
        ("пингвин-и-жираф", False, True),
    ],
)
def test_a_password_needs_12_characters_72_bytes_and_a_non_common_value(
    password: str, is_common: bool, acceptable: bool
) -> None:
    assert is_acceptable_password(password, is_common=is_common) is acceptable


def test_the_bcrypt_limit_counts_bytes() -> None:
    assert password_fits_bcrypt("é" * 36)
    assert not password_fits_bcrypt("é" * 36 + "a")


def test_common_passwords_are_compared_case_folded() -> None:
    assert normalize_common_password("PassWORD") == normalize_common_password("password")
    assert normalize_common_password(" password ") == "password"


def test_a_session_without_an_activity_key_is_idle() -> None:
    assert is_idle(None, NOW) is True


@pytest.mark.parametrize(
    ("age", "idle"),
    [
        (timedelta(0), False),
        (timedelta(minutes=29, seconds=59), False),
        (timedelta(minutes=30), True),
        (timedelta(hours=2), True),
    ],
)
def test_a_session_is_idle_after_30_minutes_without_activity(age: timedelta, idle: bool) -> None:
    assert is_idle(NOW - age, NOW) is idle


def test_the_idle_expiry_is_the_last_activity_plus_30_minutes() -> None:
    assert idle_expires_at(NOW) == NOW + timedelta(minutes=30)
