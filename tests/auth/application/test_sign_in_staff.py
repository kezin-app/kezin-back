import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest

from app.common.authorization.exceptions import AccountBannedError, AccountSuspendedError
from app.common.contracts.people import PersonRefValue
from app.common.exceptions.base import ApplicationError, DependencyUnavailableError
from app.modules.auth.application.use_cases.sign_in_staff import SignInStaffUseCase
from app.modules.auth.domain.exceptions import (
    StaffAccountDisabledError,
    StaffAccountLockedError,
    StaffCredentialsInvalidError,
)
from app.modules.auth.infrastructure.integrations.jwt_access_token_signer import (
    JwtAccessTokenSigner,
)
from app.modules.auth.infrastructure.integrations.opaque_refresh_token_generator import (
    OpaqueRefreshTokenGenerator,
)
from tests.auth.fakes import (
    JWT_ALGORITHM,
    JWT_SECRET,
    AccountReaderStub,
    FakeStaffPasswordHasher,
    InMemoryAuthRepository,
    OutboxSpy,
    StaffActivityStoreSpy,
    UnitOfWorkSpy,
    UnknownEmailAttemptStoreFake,
    account,
    staff_credentials,
)
from tests.auth.phone_verification_harness import PersonReaderStub

NOW = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)
PASSWORD = "synthetic-staff-password-1"
STORED = f"fake-hash:{PASSWORD}"


class World:
    def __init__(self, *, role: str = "admin", status: str = "active", **changes: object) -> None:
        self.user_id = uuid4()
        self.repository = InMemoryAuthRepository()
        values: dict[str, object] = {"email": "anna@example.com", "password_hash": STORED}
        values.update(changes)
        self.repository.staff_credentials[self.user_id] = staff_credentials(
            self.user_id,
            **values,  # type: ignore[arg-type]
        )
        self.accounts = AccountReaderStub(account(self.user_id, role=role, status=status))
        self.people = PersonReaderStub(
            PersonRefValue(
                user_id=self.user_id,
                display_name="Anna Admin",
                avatar=None,
                is_deleted=False,
                is_commercial=False,
            )
        )
        self.outbox = OutboxSpy()
        self.hasher = FakeStaffPasswordHasher()
        self.activity = StaffActivityStoreSpy()
        self.unit_of_work = UnitOfWorkSpy()
        self.unknown_emails = UnknownEmailAttemptStoreFake()
        self.refresh_tokens = OpaqueRefreshTokenGenerator()

    def sign_in(self, email: str = "Anna@Example.com", password: str = PASSWORD, *, at=NOW):  # type: ignore[no-untyped-def]
        use_case = SignInStaffUseCase(
            self.repository,
            self.accounts,
            self.people,
            self.outbox,
            self.hasher,
            JwtAccessTokenSigner(
                secret=JWT_SECRET, algorithm=JWT_ALGORITHM, access_expire_minutes=5
            ),
            self.refresh_tokens,
            self.activity,
            self.unit_of_work,
            self.unknown_emails,
            clock=lambda: at,
        )
        return asyncio.run(use_case.execute(email, password))

    @property
    def credentials(self):  # type: ignore[no-untyped-def]
        return self.repository.staff_credentials[self.user_id]

    def event_names(self) -> list[str]:
        return [event.name for event in self.outbox.events]


def test_a_correct_password_opens_a_staff_session() -> None:
    world = World(failed_attempts=3, is_emergency=True)

    result = world.sign_in()

    session = next(iter(world.repository.sessions.values()))
    assert (session.kind, session.platform, session.scope) == ("staff", "web", "full")
    assert session.expires_at == NOW + timedelta(minutes=30) == result.idle_expires_at
    assert session.refresh_token_hash == world.refresh_tokens.hash(result.refresh_token)
    assert world.activity.recorded == {session.id: NOW}
    claims = jwt.decode(result.access_token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    assert (claims["kind"], claims["role"], claims["scope"], claims["sub"]) == (
        "staff",
        "admin",
        "full",
        str(world.user_id),
    )
    # The access token is signed against the real clock, not the use case clock.
    assert result.access_expires_at - datetime.now(UTC) < timedelta(minutes=6)
    assert (result.staff.email, result.staff.display_name, result.staff.role) == (
        "anna@example.com",
        "Anna Admin",
        "admin",
    )
    assert result.staff.is_emergency is True
    assert world.credentials.failed_attempts == 0
    assert world.credentials.last_sign_in_at == NOW
    assert world.unit_of_work.commits == 1 and world.unit_of_work.rollbacks == 0
    assert world.event_names() == ["auth.session.created", "auth.staff.signed_in"]
    signed_in = world.outbox.events[1]
    assert signed_in.payload == {
        "user_id": world.user_id,
        "session_id": session.id,
        "is_emergency": True,
        "at": NOW,
    }
    assert world.outbox.events[0].payload["kind"] == "staff"


def test_the_refresh_token_is_not_stored_in_clear_or_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = World()
    with caplog.at_level(logging.DEBUG):
        result = world.sign_in()

    assert result.refresh_token not in caplog.text
    assert result.access_token not in caplog.text
    assert PASSWORD not in caplog.text and "anna@example.com" not in caplog.text
    assert all(
        result.refresh_token != session.refresh_token_hash
        for session in world.repository.sessions.values()
    )


def test_unknown_email_and_wrong_password_give_the_same_error_after_a_comparison() -> None:
    world = World()

    with pytest.raises(StaffCredentialsInvalidError) as unknown:
        world.sign_in("nobody@example.com")
    with pytest.raises(StaffCredentialsInvalidError) as wrong:
        world.sign_in(password="another-password-1")

    assert unknown.value.code == wrong.value.code == "STAFF_CREDENTIALS_INVALID"
    assert unknown.value.details == wrong.value.details == {}
    assert world.hasher.verifications == [None, STORED]
    assert world.repository.sessions == {}


def test_an_account_without_a_password_answers_the_generic_error_after_a_dummy_comparison() -> None:
    world = World(password_hash=None)

    with pytest.raises(StaffCredentialsInvalidError):
        world.sign_in()

    assert world.hasher.verifications == [None]


def test_a_wrong_password_counts_and_the_counter_is_committed() -> None:
    world = World(failed_attempts=2)

    with pytest.raises(StaffCredentialsInvalidError):
        world.sign_in(password="another-password-1")

    assert world.credentials.failed_attempts == 3
    assert world.credentials.locked_until is None
    assert world.unit_of_work.commits == 1
    assert world.event_names() == []
    assert world.activity.recorded == {}


def test_the_fifth_failure_locks_for_15_minutes_resets_the_counter_and_emits_the_event() -> None:
    world = World(failed_attempts=4)

    with pytest.raises(StaffAccountLockedError) as error:
        world.sign_in(password="another-password-1")

    until = NOW + timedelta(minutes=15)
    assert error.value.code == "STAFF_ACCOUNT_LOCKED"
    assert error.value.details == {"blocked_until": until}
    assert world.credentials.locked_until == until
    assert world.credentials.failed_attempts == 0
    assert world.unit_of_work.commits == 1
    assert world.event_names() == ["auth.staff.locked"]
    assert world.outbox.events[0].payload == {
        "user_id": world.user_id,
        "locked_until": until,
        "at": NOW,
    }


def test_a_locked_account_is_refused_before_the_password_is_checked() -> None:
    until = NOW + timedelta(minutes=5)
    world = World(locked_until=until)

    with pytest.raises(StaffAccountLockedError) as error:
        world.sign_in()

    assert error.value.details == {"blocked_until": until}
    assert world.hasher.verifications == []
    assert world.credentials.failed_attempts == 0
    assert world.unit_of_work.commits == 0 and world.unit_of_work.rollbacks == 1


def test_the_lock_ends_at_its_time_and_the_next_correct_password_signs_in() -> None:
    world = World(locked_until=NOW, failed_attempts=0)

    result = world.sign_in()

    assert world.credentials.locked_until is None
    assert result.staff.user_id == world.user_id


def test_a_disabled_account_is_named_only_to_its_correct_password() -> None:
    world = World(disabled_at=NOW - timedelta(days=1), failed_attempts=1)

    with pytest.raises(StaffCredentialsInvalidError):
        world.sign_in(password="another-password-1")
    assert world.credentials.failed_attempts == 2
    assert world.unit_of_work.commits == 1

    with pytest.raises(StaffAccountDisabledError) as error:
        world.sign_in()
    assert error.value.code == "STAFF_ACCOUNT_DISABLED"
    assert world.repository.sessions == {}


def test_a_disabled_account_locks_after_five_failures_like_any_other() -> None:
    world = World(disabled_at=NOW - timedelta(days=1), failed_attempts=4)

    with pytest.raises(StaffAccountLockedError):
        world.sign_in(password="another-password-1")

    assert world.credentials.locked_until == NOW + timedelta(minutes=15)
    with pytest.raises(StaffAccountLockedError):
        world.sign_in()


def _refusal(world: World, email: str, *, at: datetime = NOW) -> tuple[str, object]:
    with pytest.raises(ApplicationError) as error:
        world.sign_in(email, "another-password-1", at=at)
    return error.value.code, error.value.details


def test_an_unknown_email_is_refused_and_locked_exactly_like_a_staff_email() -> None:
    staff, unknown = World(), World()
    times = [NOW + timedelta(seconds=second) for second in range(7)]
    # The lock of the fifth failure ends, and the count starts again.
    times += [NOW + timedelta(minutes=16, seconds=second) for second in range(5)]

    for at in times:
        assert _refusal(staff, "anna@example.com", at=at) == _refusal(
            unknown, " Nobody@Example.com ", at=at
        )

    assert staff.hasher.verifications == [STORED] * len(staff.hasher.verifications)
    assert unknown.hasher.verifications == [None] * len(staff.hasher.verifications)
    assert len(staff.hasher.verifications) == 10
    assert set(unknown.unknown_emails.entries) == {"nobody@example.com"}
    assert unknown.repository.locked_unknown_emails == ["nobody@example.com"] * len(times)
    assert unknown.event_names() == []


@pytest.mark.parametrize(
    ("error_type", "status", "code"),
    [
        (AccountSuspendedError, "suspended", "ACCOUNT_SUSPENDED"),
        (AccountBannedError, "banned", "ACCOUNT_BANNED"),
    ],
)
def test_a_restricted_account_is_refused_with_its_status(
    error_type: type[ApplicationError], status: str, code: str
) -> None:
    world = World(status=status, failed_attempts=2)

    with pytest.raises(error_type) as error:
        world.sign_in()

    assert error.value.code == code
    assert world.repository.sessions == {}
    assert world.event_names() == []
    assert world.credentials.failed_attempts == 2


@pytest.mark.parametrize(
    ("role", "status"),
    [("user", "active"), ("admin", "deleted"), ("admin", "deletion_requested")],
)
def test_an_account_that_cannot_be_staff_never_signs_in(role: str, status: str) -> None:
    world = World(role=role, status=status)

    with pytest.raises(StaffCredentialsInvalidError):
        world.sign_in()

    assert world.repository.sessions == {}


def test_a_missing_users_row_never_signs_in() -> None:
    world = World()
    world.accounts.accounts.clear()

    with pytest.raises(StaffCredentialsInvalidError):
        world.sign_in()


def test_a_redis_failure_fails_the_sign_in_and_rolls_back() -> None:
    world = World(failed_attempts=2)
    world.activity.fail = True

    with pytest.raises(DependencyUnavailableError):
        world.sign_in()

    assert world.unit_of_work.commits == 0 and world.unit_of_work.rollbacks == 1
