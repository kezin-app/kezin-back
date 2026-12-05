import asyncio

import pytest

from app.modules.auth.infrastructure.integrations.bcrypt_staff_password_hasher import (
    BcryptStaffPasswordHasher,
)

PASSWORD = "synthetic-staff-password-1"


def _hasher() -> BcryptStaffPasswordHasher:
    return BcryptStaffPasswordHasher(rounds=4)


def test_a_hash_verifies_only_its_password() -> None:
    hasher = _hasher()

    stored = asyncio.run(hasher.hash(PASSWORD))

    assert stored.startswith("$2b$04$")
    assert PASSWORD not in stored
    assert asyncio.run(hasher.verify(PASSWORD, stored)) is True
    assert asyncio.run(hasher.verify(PASSWORD + "x", stored)) is False


def test_hashes_of_one_password_differ() -> None:
    hasher = _hasher()

    assert asyncio.run(hasher.hash(PASSWORD)) != asyncio.run(hasher.hash(PASSWORD))


def test_without_a_hash_the_answer_is_false_after_a_dummy_comparison() -> None:
    hasher = _hasher()

    assert asyncio.run(hasher.verify(PASSWORD, None)) is False


def test_a_malformed_stored_hash_never_matches() -> None:
    hasher = _hasher()

    assert asyncio.run(hasher.verify(PASSWORD, "not-a-bcrypt-hash")) is False
    assert asyncio.run(hasher.verify(PASSWORD, "é")) is False


def test_a_password_in_a_non_ascii_script_round_trips() -> None:
    hasher = _hasher()
    password = "парольпароль12"

    assert asyncio.run(hasher.verify(password, asyncio.run(hasher.hash(password)))) is True


def test_the_cost_is_checked() -> None:
    with pytest.raises(ValueError):
        BcryptStaffPasswordHasher(rounds=3)


def test_the_application_hashes_at_the_production_cost() -> None:
    from app.core.dependencies import get_staff_password_hasher
    from app.modules.auth.infrastructure.integrations.bcrypt_staff_password_hasher import (
        BCRYPT_ROUNDS,
    )

    stored = asyncio.run(get_staff_password_hasher().hash(PASSWORD))

    # Integration tests swap in a cheap hasher; the wiring itself keeps the production cost.
    assert BCRYPT_ROUNDS == 12
    assert stored.startswith("$2b$12$")
