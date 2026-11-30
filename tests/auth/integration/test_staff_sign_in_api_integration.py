"""`admin_auth_set_up_password` and `admin_auth_sign_in` against the stack: the real bcrypt
hasher, the real Redis and PostgreSQL, the real outbox (admin foundation story 13-3)."""

import asyncio
import hashlib
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from functools import cache
from http.cookies import SimpleCookie
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import select, update

from app.common.authorization.enums import UserRole, UserStatus
from app.common.exceptions.base import DependencyUnavailableError
from app.core.dependencies import build_event_registry, get_staff_activity_store
from app.core.outbox.models import OutboxEventModel
from app.core.outbox.store import OutboxStore
from app.modules.auth.infrastructure.integrations.bcrypt_staff_password_hasher import (
    BcryptStaffPasswordHasher,
)
from app.modules.auth.infrastructure.integrations.opaque_setup_token_generator import (
    OpaqueSetupTokenGenerator,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import (
    AuthSessionModel,
    AuthStaffCredentialModel,
)
from app.modules.auth.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAuthRepository,
)
from app.modules.auth.public.staff_credential_service import AuthStaffCredentialService
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import app_profile_fields, run_db_operation, set_user_role_and_status

pytestmark = pytest.mark.integration

SIGN_IN = "/v1/admin/auth/sign-in"
SETUP = "/v1/admin/auth/password-setup"
PASSWORD = "synthetic-staff-password-1"
NEW_PASSWORD = "synthetic-new-password-2"


@cache
def _stored_hash() -> str:
    return asyncio.run(BcryptStaffPasswordHasher().hash(PASSWORD))


class Staff:
    """A staff account seeded with a users row and credentials that already hold a password."""

    def __init__(self, role: str = "admin", **credentials: Any) -> None:
        self.user_id = uuid4()
        self.email = f"staff-{self.user_id.hex[:8]}@example.com"
        self.role = role
        self.display_name = "Anna Admin"
        values: dict[str, Any] = {
            "password_hash": _stored_hash(),
            "password_set_at": datetime.now(UTC),
            "failed_attempts": 0,
        }
        values.update(credentials)

        async def command(session) -> None:
            session.add(
                UserModel(
                    **{**app_profile_fields(), "display_name": self.display_name},
                    id=self.user_id,
                    role=role,
                    status="active",
                    authorization_version=1,
                    created_at=datetime.now(UTC),
                )
            )
            await session.flush()
            session.add(AuthStaffCredentialModel(user_id=self.user_id, email=self.email, **values))
            await session.commit()

        run_db_operation(command)

    def credentials(self) -> AuthStaffCredentialModel:
        async def query(session) -> AuthStaffCredentialModel:
            return await session.get(AuthStaffCredentialModel, self.user_id)

        return run_db_operation(query)

    def update_credentials(self, **values: Any) -> None:
        async def command(session) -> None:
            await session.execute(
                update(AuthStaffCredentialModel)
                .where(AuthStaffCredentialModel.user_id == self.user_id)
                .values(**values)
            )
            await session.commit()

        run_db_operation(command)

    def sessions(self) -> list[AuthSessionModel]:
        async def query(session) -> list[AuthSessionModel]:
            result = await session.execute(
                select(AuthSessionModel).where(AuthSessionModel.user_id == self.user_id)
            )
            return list(result.scalars())

        return run_db_operation(query)

    def events(self, name: str) -> list[dict[str, Any]]:
        async def query(session) -> list[dict[str, Any]]:
            result = await session.execute(
                select(OutboxEventModel.payload).where(OutboxEventModel.name == name)
            )
            return [dict(p) for p in result.scalars() if p["user_id"] == str(self.user_id)]

        return run_db_operation(query)

    def sign_in(self, client: TestClient, password: str = PASSWORD, *, email: str | None = None):  # type: ignore[no-untyped-def]
        return client.post(
            SIGN_IN,
            headers={"Accept-Language": "en"},
            json={"email": email or self.email, "password": password},
        )


@pytest.fixture()
def client(integration_client: TestClient) -> TestClient:
    return integration_client


def _redis_get(settings: Any, key: str) -> tuple[bytes | None, int]:
    async def read() -> tuple[bytes | None, int]:
        redis = Redis.from_url(settings.redis_url, decode_responses=False)
        try:
            return await redis.get(key), await redis.ttl(key)
        finally:
            await redis.aclose()

    return asyncio.run(read())


def _cookie(response: Any) -> SimpleCookie:
    cookie: SimpleCookie = SimpleCookie()
    cookie.load(response.headers["set-cookie"])
    return cookie


def test_the_first_password_is_set_from_the_link_and_the_member_signs_in(
    client: TestClient,
) -> None:
    user_id = uuid4()
    email = "Anna.Invited@Example.com"
    events = build_event_registry()
    tokens = OpaqueSetupTokenGenerator()

    async def invite(session) -> Any:
        session.add(
            UserModel(
                **app_profile_fields(),
                id=user_id,
                role="moderator",
                status="active",
                authorization_version=1,
                created_at=datetime.now(UTC),
            )
        )
        await session.flush()
        service = AuthStaffCredentialService(
            repository_for=SqlAlchemyAuthRepository,
            outbox_for=lambda s: OutboxStore(s, events),
            access_state=_Unused(),  # type: ignore[arg-type]
            setup_tokens=tokens,
        )
        result = await service.create_credentials(session, user_id, email, False)
        await session.commit()
        return result

    invitation = run_db_operation(invite)

    before = client.post(SIGN_IN, json={"email": email, "password": NEW_PASSWORD})
    assert_error_response(before, status=401, error_code="STAFF_CREDENTIALS_INVALID")

    setup = client.post(
        SETUP,
        headers={"Accept-Language": "en"},
        json={"setup_token": invitation.setup_token, "password": NEW_PASSWORD},
    )
    assert setup.status_code == 200
    assert_matches_contract_schema(setup.json(), "SuccessResponse")
    assert NEW_PASSWORD not in setup.text and invitation.setup_token not in setup.text

    again = client.post(
        SETUP, json={"setup_token": invitation.setup_token, "password": "synthetic-third-3"}
    )
    assert_error_response(again, status=410, error_code="SETUP_TOKEN_INVALID")

    signed_in = client.post(SIGN_IN, json={"email": email.upper(), "password": NEW_PASSWORD})
    assert signed_in.status_code == 200
    assert signed_in.json()["staff"]["email"] == email.lower()
    assert signed_in.json()["staff"]["role"] == "moderator"


class _Unused:
    pass


def test_a_correct_password_opens_the_session_the_cookie_and_the_events(
    client: TestClient, integration_settings: Any
) -> None:
    staff = Staff(is_emergency=True, failed_attempts=3)

    response = staff.sign_in(client)

    assert response.status_code == 200
    body = response.json()
    assert_matches_contract_schema(body, "AuthStaffSessionResponse")
    assert set(body) == {
        "access_token",
        "token_type",
        "access_expires_at",
        "idle_expires_at",
        "staff",
    }
    assert body["staff"] == {
        "user_id": str(staff.user_id),
        "email": staff.email,
        "display_name": "Anna Admin",
        "role": "admin",
        "is_emergency": True,
    }

    cookie = _cookie(response)["kezin_staff_refresh"]
    refresh_token = cookie.value
    assert refresh_token and refresh_token not in response.text
    assert cookie["httponly"] is True and cookie["secure"] is True
    assert cookie["samesite"].lower() == "strict"
    assert cookie["path"] == "/v1/admin/auth"
    assert not cookie["max-age"] and not cookie["expires"]

    claims = jwt.decode(
        body["access_token"], integration_settings.jwt_secret_key, algorithms=["HS256"]
    )
    assert (claims["kind"], claims["role"], claims["scope"], claims["sub"]) == (
        "staff",
        "admin",
        "full",
        str(staff.user_id),
    )
    assert claims["exp"] - claims["iat"] == 300

    [session] = staff.sessions()
    assert (session.kind, session.platform, session.scope) == ("staff", "web", "full")
    assert session.refresh_token_hash == hashlib.sha256(refresh_token.encode()).hexdigest()
    assert session.expires_at - session.created_at == timedelta(minutes=30)
    assert str(session.id) == claims["sid"]
    idle = datetime.fromisoformat(body["idle_expires_at"])
    assert abs(idle - session.expires_at) < timedelta(seconds=1)

    activity, ttl = _redis_get(integration_settings, f"auth:staff_activity:{session.id}")
    assert activity is not None and 0 < ttl <= 1800
    assert abs(datetime.fromisoformat(activity.decode()) - session.created_at) < timedelta(
        seconds=2
    )

    stored = staff.credentials()
    assert stored.failed_attempts == 0 and stored.locked_until is None
    assert stored.last_sign_in_at is not None

    [signed_in] = staff.events("auth.staff.signed_in")
    assert signed_in["session_id"] == str(session.id) and signed_in["is_emergency"] is True
    assert set(signed_in) == {"user_id", "session_id", "is_emergency", "at"}
    [created] = staff.events("auth.session.created")
    assert created["kind"] == "staff" and created["platform"] == "web"


def test_unknown_email_and_wrong_password_answer_identically(client: TestClient) -> None:
    staff = Staff()

    unknown = staff.sign_in(client, email="nobody@example.com")
    wrong = staff.sign_in(client, "synthetic-wrong-password-1")

    first = assert_error_response(unknown, status=401, error_code="STAFF_CREDENTIALS_INVALID")
    second = assert_error_response(wrong, status=401, error_code="STAFF_CREDENTIALS_INVALID")
    assert first == second
    assert first["message"] == "Wrong e-mail or password"
    assert staff.credentials().failed_attempts == 1
    assert staff.sessions() == []


def test_five_wrong_passwords_lock_for_fifteen_minutes_and_the_lock_ends(
    client: TestClient,
) -> None:
    staff = Staff()

    first_four = [staff.sign_in(client, "synthetic-wrong-password-1") for _ in range(4)]
    assert [r.status_code for r in first_four] == [401] * 4
    assert staff.credentials().failed_attempts == 4

    fifth = staff.sign_in(client, "synthetic-wrong-password-1")
    body = assert_error_response(fifth, status=403, error_code="STAFF_ACCOUNT_LOCKED")
    blocked_until = datetime.fromisoformat(body["details"]["blocked_until"])
    assert (
        timedelta(minutes=14, seconds=50)
        < blocked_until - datetime.now(UTC)
        <= timedelta(minutes=15)
    )
    stored = staff.credentials()
    assert stored.failed_attempts == 0 and stored.locked_until == blocked_until
    [locked] = staff.events("auth.staff.locked")
    assert set(locked) == {"user_id", "locked_until", "at"}
    assert datetime.fromisoformat(locked["locked_until"]) == blocked_until

    correct_while_locked = staff.sign_in(client)
    assert_error_response(correct_while_locked, status=403, error_code="STAFF_ACCOUNT_LOCKED")
    assert staff.sessions() == []
    assert len(staff.events("auth.staff.locked")) == 1

    staff.update_credentials(locked_until=datetime.now(UTC) - timedelta(seconds=1))
    assert staff.sign_in(client).status_code == 200
    assert staff.credentials().failed_attempts == 0


def test_concurrent_wrong_passwords_lock_exactly_once(client: TestClient) -> None:
    staff = Staff()
    barrier = Barrier(7)

    def attempt(_: int) -> tuple[int, str]:
        barrier.wait()
        response = staff.sign_in(client, "synthetic-wrong-password-1")
        return response.status_code, response.json()["details"]["error_code"]

    with ThreadPoolExecutor(max_workers=7) as pool:
        outcomes = list(pool.map(attempt, range(7)))

    assert sorted(outcomes) == sorted(
        [(401, "STAFF_CREDENTIALS_INVALID")] * 4 + [(403, "STAFF_ACCOUNT_LOCKED")] * 3
    )
    assert len(staff.events("auth.staff.locked")) == 1
    assert staff.credentials().locked_until is not None


def test_a_disabled_account_is_named_only_to_its_correct_password(client: TestClient) -> None:
    staff = Staff(disabled_at=datetime.now(UTC) - timedelta(days=1))

    wrong = staff.sign_in(client, "synthetic-wrong-password-1")
    correct = staff.sign_in(client)

    assert_error_response(wrong, status=401, error_code="STAFF_CREDENTIALS_INVALID")
    assert_error_response(correct, status=403, error_code="STAFF_ACCOUNT_DISABLED")
    assert staff.credentials().failed_attempts == 0
    assert staff.sessions() == []


@pytest.mark.parametrize(
    ("status", "code"),
    [(UserStatus.SUSPENDED, "ACCOUNT_SUSPENDED"), (UserStatus.BANNED, "ACCOUNT_BANNED")],
)
def test_a_suspended_or_banned_staff_account_is_refused(
    client: TestClient, status: UserStatus, code: str
) -> None:
    staff = Staff()
    set_user_role_and_status(client, staff.user_id, role=UserRole.ADMIN, status=status)

    response = staff.sign_in(client)

    assert_error_response(response, status=403, error_code=code)
    assert staff.sessions() == []
    assert staff.events("auth.staff.signed_in") == []


def test_an_account_whose_role_is_not_staff_never_signs_in(client: TestClient) -> None:
    staff = Staff()
    set_user_role_and_status(client, staff.user_id, role=UserRole.USER, status=UserStatus.ACTIVE)

    response = staff.sign_in(client)

    assert_error_response(response, status=401, error_code="STAFF_CREDENTIALS_INVALID")
    assert staff.sessions() == []


def test_a_redis_failure_fails_the_sign_in_closed(client: TestClient) -> None:
    staff = Staff()

    class FailingStore:
        async def record(self, session_id: UUID, *, at: datetime) -> None:
            raise DependencyUnavailableError("redis")

    application: Any = client.app
    application.dependency_overrides[get_staff_activity_store] = FailingStore
    try:
        response = staff.sign_in(client)
    finally:
        application.dependency_overrides.pop(get_staff_activity_store, None)

    assert_error_response(response, status=503, error_code="DEPENDENCY_UNAVAILABLE")
    assert staff.sessions() == []
    assert staff.events("auth.staff.signed_in") == []


def test_the_sign_in_body_is_validated(client: TestClient) -> None:
    for body in (
        {"email": "a@example.com"},
        {"email": "a@example.com", "password": ""},
        {"email": "a@example.com", "password": "é" * 37},
        {"email": "a@example.com", "password": "x", "extra": 1},
    ):
        response = client.post(SIGN_IN, json=body)
        assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


def _invite(staff: Staff, *, expires_in: timedelta = timedelta(hours=72)) -> str:
    token = OpaqueSetupTokenGenerator().generate()
    staff.update_credentials(
        password_hash=None,
        password_set_at=None,
        setup_token_hash=hashlib.sha256(token.encode()).hexdigest(),
        setup_token_expires_at=datetime.now(UTC) + expires_in,
        failed_attempts=3,
        locked_until=datetime.now(UTC) + timedelta(minutes=10),
    )
    return token


def test_setting_the_password_voids_the_link_the_counter_and_the_lock(client: TestClient) -> None:
    staff = Staff()
    token = _invite(staff)

    response = client.post(SETUP, json={"setup_token": token, "password": NEW_PASSWORD})

    assert response.status_code == 200
    stored = staff.credentials()
    assert stored.password_hash and stored.password_hash.startswith("$2b$12$")
    assert NEW_PASSWORD not in stored.password_hash
    assert stored.setup_token_hash is None and stored.setup_token_expires_at is None
    assert stored.failed_attempts == 0 and stored.locked_until is None
    assert stored.password_set_at is not None
    assert staff.sign_in(client, NEW_PASSWORD).status_code == 200


def test_an_unknown_or_expired_link_is_gone(client: TestClient) -> None:
    staff = Staff()
    expired = _invite(staff, expires_in=timedelta(seconds=-1))

    for token in (expired, "u" * 43):
        response = client.post(SETUP, json={"setup_token": token, "password": NEW_PASSWORD})
        assert_error_response(response, status=410, error_code="SETUP_TOKEN_INVALID")
    assert staff.credentials().password_hash is None


def test_a_weak_password_is_refused_and_the_link_survives(client: TestClient) -> None:
    staff = Staff()
    token = _invite(staff)

    for password in ("PasswordPassword", "iloveyou123456"):
        response = client.post(SETUP, json={"setup_token": token, "password": password})
        body = assert_error_response(response, status=422, error_code="PASSWORD_TOO_WEAK")
        assert body["details"]["field_errors"][0]["field_name"] == "password"
    for password in ("x" * 11, "é" * 37):
        response = client.post(SETUP, json={"setup_token": token, "password": password})
        assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert staff.credentials().password_hash is None

    ok = client.post(SETUP, json={"setup_token": token, "password": NEW_PASSWORD})
    assert ok.status_code == 200


def test_a_reissued_link_voids_the_old_one(client: TestClient) -> None:
    staff = Staff()
    old = _invite(staff)
    new = _invite(staff)

    refused = client.post(SETUP, json={"setup_token": old, "password": NEW_PASSWORD})
    accepted = client.post(SETUP, json={"setup_token": new, "password": NEW_PASSWORD})

    assert_error_response(refused, status=410, error_code="SETUP_TOKEN_INVALID")
    assert accepted.status_code == 200


def test_the_staff_operations_are_limited_by_ip(client: TestClient) -> None:
    unknown = {"email": "nobody@example.com", "password": "synthetic-wrong-password-1"}
    statuses = [client.post(SIGN_IN, json=unknown).status_code for _ in range(60)]

    rejected = client.post(SIGN_IN, json=unknown)
    setup_rejected = client.post(SETUP, json={"setup_token": "u" * 43, "password": NEW_PASSWORD})

    assert statuses == [401] * 60
    assert_error_response(rejected, status=429, error_code="RATE_LIMITED")
    assert_error_response(setup_rejected, status=429, error_code="RATE_LIMITED")


@pytest.fixture(autouse=True)
def _no_leftover_overrides(client: TestClient) -> Generator[None]:
    yield
    application: Any = client.app
    application.dependency_overrides.pop(get_staff_activity_store, None)
