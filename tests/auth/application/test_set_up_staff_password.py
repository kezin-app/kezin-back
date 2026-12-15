import asyncio
import hashlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.modules.auth.application.use_cases.set_up_staff_password import (
    SetUpStaffPasswordUseCase,
)
from app.modules.auth.domain.exceptions import PasswordTooWeakError, SetupTokenInvalidError
from app.modules.auth.infrastructure.integrations.file_common_password_provider import (
    FileCommonPasswordProvider,
)
from app.modules.auth.infrastructure.integrations.opaque_setup_token_generator import (
    OpaqueSetupTokenGenerator,
)
from tests.auth.fakes import (
    FakeStaffPasswordHasher,
    InMemoryAuthRepository,
    UnitOfWorkSpy,
    staff_credentials,
)

NOW = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)
TOKEN = "t" * 43
GOOD_PASSWORD = "synthetic-new-password-1"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class World:
    def __init__(self, **changes: object) -> None:
        self.user_id = uuid4()
        self.repository = InMemoryAuthRepository()
        values: dict[str, object] = {
            "password_hash": None,
            "setup_token_hash": _hash(TOKEN),
            "setup_token_expires_at": NOW + timedelta(hours=1),
            "failed_attempts": 3,
            "locked_until": NOW + timedelta(minutes=5),
        }
        values.update(changes)
        self.repository.staff_credentials[self.user_id] = staff_credentials(
            self.user_id,
            **values,  # type: ignore[arg-type]
        )
        self.unit_of_work = UnitOfWorkSpy()

    def set_up(self, token: str = TOKEN, password: str = GOOD_PASSWORD) -> None:
        use_case = SetUpStaffPasswordUseCase(
            self.repository,
            OpaqueSetupTokenGenerator(),
            FakeStaffPasswordHasher(),
            FileCommonPasswordProvider(frozenset({"passwordpassword"})),
            self.unit_of_work,
            clock=lambda: NOW,
        )
        asyncio.run(use_case.execute(token, password))

    @property
    def credentials(self):  # type: ignore[no-untyped-def]
        return self.repository.staff_credentials[self.user_id]


def test_a_valid_link_sets_the_password_and_voids_the_link_the_counter_and_the_lock() -> None:
    world = World()

    world.set_up()

    stored = world.credentials
    assert stored.password_hash == f"fake-hash:{GOOD_PASSWORD}"
    assert stored.password_set_at == NOW
    assert stored.setup_token_hash is None and stored.setup_token_expires_at is None
    assert stored.failed_attempts == 0 and stored.locked_until is None
    assert world.unit_of_work.commits == 1
    assert world.repository.locked_staff == [world.user_id]


def test_the_link_cannot_be_used_twice() -> None:
    world = World()
    world.set_up()

    with pytest.raises(SetupTokenInvalidError) as error:
        world.set_up(password="synthetic-other-password-2")

    assert error.value.code == "SETUP_TOKEN_INVALID"
    assert world.credentials.password_hash == f"fake-hash:{GOOD_PASSWORD}"


@pytest.mark.parametrize(
    "changes",
    [
        {"setup_token_expires_at": NOW},
        {"setup_token_expires_at": NOW - timedelta(seconds=1)},
        {"setup_token_hash": _hash("x" * 43)},
        {"setup_token_hash": None, "setup_token_expires_at": None},
    ],
)
def test_an_expired_replaced_or_missing_link_is_invalid(changes: dict[str, object]) -> None:
    world = World(**changes)

    with pytest.raises(SetupTokenInvalidError):
        world.set_up()

    assert world.credentials.password_hash is None
    assert world.unit_of_work.commits == 0 and world.unit_of_work.rollbacks == 1


@pytest.mark.parametrize(
    "password",
    [
        "short-pw-1",
        "elevenchars",
        "PasswordPassword",
        " passwordpassword ",
        "é" * 37,
        " " * 12,
        "x" * 12,
        "qwerty123456",
    ],
)
def test_a_weak_password_is_refused_and_the_link_stays_usable(password: str) -> None:
    world = World()

    with pytest.raises(PasswordTooWeakError) as error:
        world.set_up(password=password)

    assert error.value.code == "PASSWORD_TOO_WEAK"
    assert error.value.details["field_errors"][0]["field_name"] == "password"
    assert world.credentials.password_hash is None
    assert world.credentials.setup_token_hash == _hash(TOKEN)
    assert world.unit_of_work.commits == 0

    world.set_up()
    assert world.credentials.password_hash is not None


def test_a_password_of_exactly_72_bytes_and_12_characters_is_accepted() -> None:
    World().set_up(password="k7-mq!zr" * 9)
    World().set_up(password="tr4-mnv8-qzk")
    World().set_up(password="é1ü2ö3ä4å5ñ" * 3 + "ç7ø8æ9")
