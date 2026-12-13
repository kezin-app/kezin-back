"""`admin_auth_refresh_token`, `admin_auth_sign_out` and `admin_auth_get_current_staff` against the
stack: real Redis activity keys, real PostgreSQL rows, the real outbox (story 13-4)."""

import asyncio
import time
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from typing import Annotated, Any
from uuid import UUID

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from redis.asyncio import Redis

from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole, UserRole, UserStatus
from app.common.authorization.redis_store import RedisAccessStateStore
from app.common.exceptions.base import DependencyUnavailableError
from app.core.authentication import require_staff_roles
from app.core.dependencies import get_access_state_store, get_staff_activity_store
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    auth_headers,
    create_authenticated_user,
    set_user_role_and_status,
)

pytestmark = pytest.mark.integration

REFRESH = "/v1/admin/auth/refresh"
SIGN_OUT = "/v1/admin/auth/sign-out"
ME = "/v1/admin/auth/me"
COOKIE = "kezin_staff_refresh"


@pytest.fixture()
def client(integration_client: TestClient) -> TestClient:
    return integration_client


@pytest.fixture(autouse=True)
def _no_leftover_overrides(client: TestClient) -> Generator[None]:
    yield
    application: Any = client.app
    application.dependency_overrides.pop(get_staff_activity_store, None)
    application.dependency_overrides.pop(get_access_state_store, None)


class Signed:
    """A signed-in staff member: the access token and the cookie value of the sign-in."""

    def __init__(self, client: TestClient, staff: Staff) -> None:
        response = staff.sign_in(client)
        assert response.status_code == 200, response.text
        self.client = client
        self.staff = staff
        self.access_token: str = response.json()["access_token"]
        self.refresh_token: str = _cookie(response)[COOKIE].value
        self.session_id: UUID = staff.sessions()[-1].id

    def me(self, access_token: str | None = None):  # type: ignore[no-untyped-def]
        return self.client.get(ME, headers=auth_headers(access_token or self.access_token))

    def refresh(self, token: str | None = None):  # type: ignore[no-untyped-def]
        token = token or self.refresh_token
        return self.client.post(REFRESH, headers={"Cookie": f"{COOKIE}={token}"})

    def sign_out(self):  # type: ignore[no-untyped-def]
        return self.client.post(SIGN_OUT, headers=auth_headers(self.access_token))


def _cookie(response: Any) -> SimpleCookie:
    cookie: SimpleCookie = SimpleCookie()
    cookie.load(response.headers["set-cookie"])
    return cookie


def _redis(settings: Any, operation: Any) -> Any:
    async def run() -> Any:
        redis = Redis.from_url(settings.redis_url, decode_responses=False)
        try:
            return await operation(redis)
        finally:
            await redis.aclose()

    return asyncio.run(run())


def _activity(settings: Any, session_id: UUID) -> datetime | None:
    async def read(redis: Redis) -> bytes | None:
        return await redis.get(f"auth:staff_activity:{session_id}")

    raw = _redis(settings, read)
    return None if raw is None else datetime.fromisoformat(raw.decode())


def _set_activity(settings: Any, session_id: UUID, at: datetime | None) -> None:
    async def write(redis: Redis) -> None:
        key = f"auth:staff_activity:{session_id}"
        if at is None:
            await redis.delete(key)
        else:
            await redis.set(key, at.isoformat(), ex=1800)

    _redis(settings, write)


# --- refresh ---------------------------------------------------------------------------------


def test_refresh_rotates_the_cookie_and_flushes_the_activity_into_the_row(
    client: TestClient, integration_settings: Any
) -> None:
    signed = Signed(client, Staff("moderator", is_emergency=True))
    last_activity = datetime.now(UTC) - timedelta(minutes=12)
    _set_activity(integration_settings, signed.session_id, last_activity)

    response = signed.refresh()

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
    assert body["staff"]["role"] == "moderator" and body["staff"]["is_emergency"] is True
    assert datetime.fromisoformat(body["idle_expires_at"]) == last_activity + timedelta(minutes=30)
    assert response.headers["cache-control"] == "no-store"

    cookie = _cookie(response)[COOKIE]
    assert cookie.value and cookie.value != signed.refresh_token
    assert cookie.value not in response.text
    assert cookie["httponly"] is True and cookie["secure"] is True
    assert cookie["samesite"].lower() == "strict" and cookie["path"] == "/v1/admin/auth"
    assert not cookie["max-age"] and not cookie["expires"]

    [row] = signed.staff.sessions()
    assert row.last_active_at == last_activity
    assert row.expires_at == last_activity + timedelta(minutes=30)
    assert row.previous_refresh_token_hash is not None and row.revoked_at is None
    # A refresh is not activity: the key still holds the last request's time.
    assert _activity(integration_settings, signed.session_id) == last_activity

    assert signed.me(body["access_token"]).status_code == 200
    assert signed.refresh(cookie.value).status_code == 200


def test_a_rotated_token_presented_again_revokes_the_session(client: TestClient) -> None:
    signed = Signed(client, Staff())
    first = signed.refresh()
    assert first.status_code == 200

    reuse = signed.refresh()

    assert_error_response(reuse, status=401, error_code="REFRESH_TOKEN_INVALID")
    [row] = signed.staff.sessions()
    assert row.revoke_reason == "token_reuse"
    assert_error_response(
        signed.me(first.json()["access_token"]), status=401, error_code="SESSION_REVOKED"
    )
    assert_error_response(
        signed.refresh(_cookie(first)[COOKIE].value), status=401, error_code="SESSION_REVOKED"
    )


@pytest.mark.parametrize("cookie", [None, "", "unknown-token"])
def test_a_missing_or_unknown_cookie_is_refresh_token_invalid(
    client: TestClient, cookie: str | None
) -> None:
    headers = {} if cookie is None else {"Cookie": f"{COOKIE}={cookie}"}

    response = client.post(REFRESH, headers=headers)

    assert_error_response(response, status=401, error_code="REFRESH_TOKEN_INVALID")


@pytest.mark.parametrize("last_activity", [timedelta(minutes=31), None])
def test_an_idle_session_cannot_refresh_and_is_revoked(
    client: TestClient, integration_settings: Any, last_activity: timedelta | None
) -> None:
    signed = Signed(client, Staff())
    _set_activity(
        integration_settings,
        signed.session_id,
        None if last_activity is None else datetime.now(UTC) - last_activity,
    )

    response = signed.refresh()

    assert_error_response(response, status=401, error_code="SESSION_IDLE_EXPIRED")
    assert "set-cookie" not in response.headers
    [row] = signed.staff.sessions()
    assert row.revoke_reason == "idle_timeout" and row.revoked_at is not None
    [event] = [e for e in signed.staff.events("auth.session.revoked")]
    assert event["reason"] == "idle_timeout" and event["session_id"] == str(row.id)
    assert_error_response(signed.me(), status=401, error_code="SESSION_REVOKED")


def test_a_refresh_every_few_minutes_without_requests_does_not_keep_the_session_alive(
    client: TestClient, integration_settings: Any
) -> None:
    signed = Signed(client, Staff())
    _set_activity(
        integration_settings, signed.session_id, datetime.now(UTC) - timedelta(minutes=29)
    )

    first = signed.refresh()
    assert first.status_code == 200
    _set_activity(
        integration_settings, signed.session_id, datetime.now(UTC) - timedelta(minutes=31)
    )

    assert_error_response(
        signed.refresh(_cookie(first)[COOKIE].value), status=401, error_code="SESSION_IDLE_EXPIRED"
    )


def test_refresh_is_refused_for_a_suspended_or_disabled_account(client: TestClient) -> None:
    suspended = Signed(client, Staff())
    set_user_role_and_status(
        client, suspended.staff.user_id, role=UserRole.ADMIN, status=UserStatus.SUSPENDED
    )
    assert_error_response(suspended.refresh(), status=403, error_code="ACCOUNT_SUSPENDED")

    disabled = Signed(client, Staff())
    disabled.staff.update_credentials(disabled_at=datetime.now(UTC))
    assert_error_response(disabled.refresh(), status=401, error_code="REFRESH_TOKEN_INVALID")


def test_a_redis_error_on_the_activity_key_fails_the_refresh(client: TestClient) -> None:
    signed = Signed(client, Staff())

    class FailingStore:
        async def get(self, session_id: UUID) -> datetime | None:
            raise DependencyUnavailableError("redis")

    application: Any = client.app
    application.dependency_overrides[get_staff_activity_store] = FailingStore
    response = signed.refresh()
    application.dependency_overrides.pop(get_staff_activity_store, None)

    assert_error_response(response, status=503, error_code="DEPENDENCY_UNAVAILABLE")
    [row] = signed.staff.sessions()
    assert row.revoked_at is None and row.previous_refresh_token_hash is None


# --- the staff bearer, current staff, idle expiry -------------------------------------------------


def test_current_staff_returns_the_identity_and_the_request_counts_as_activity(
    client: TestClient, integration_settings: Any
) -> None:
    signed = Signed(client, Staff("support", is_emergency=False))
    _set_activity(
        integration_settings, signed.session_id, datetime.now(UTC) - timedelta(minutes=10)
    )

    response = signed.me()

    assert response.status_code == 200
    body = response.json()
    assert_matches_contract_schema(body, "AuthStaffMeResponse")
    assert body["staff"] == {
        "user_id": str(signed.staff.user_id),
        "email": signed.staff.email,
        "display_name": "Anna Admin",
        "role": "support",
        "is_emergency": False,
    }
    recorded = _activity(integration_settings, signed.session_id)
    assert recorded is not None and datetime.now(UTC) - recorded < timedelta(seconds=10)
    assert abs(
        datetime.fromisoformat(body["idle_expires_at"]) - (recorded + timedelta(minutes=30))
    ) < timedelta(seconds=1)


STAFF_ALERTS = "/v1/admin/notifications/staff-alerts"
BACKGROUND = {"X-Background-Request": "true"}


def test_a_session_that_is_only_polled_expires_after_30_minutes_and_a_used_one_does_not(
    client: TestClient, integration_settings: Any
) -> None:
    polled = Signed(client, Staff("moderator"))
    used = Signed(client, Staff("moderator"))
    # Both were last used 30 minutes ago less two seconds.
    last_activity = datetime.now(UTC) - timedelta(minutes=30) + timedelta(seconds=2)
    for signed in (polled, used):
        _set_activity(integration_settings, signed.session_id, last_activity)

    def poll(signed: Signed, headers: dict[str, str]):  # type: ignore[no-untyped-def]
        return client.get(
            STAFF_ALERTS,
            params={"limit": 1, "unread_only": True},
            headers=auth_headers(signed.access_token) | headers,
        )

    assert poll(polled, BACKGROUND).status_code == 200
    assert poll(used, {}).status_code == 200
    assert _activity(integration_settings, polled.session_id) == last_activity
    assert _activity(integration_settings, used.session_id) > last_activity  # type: ignore[operator]

    time.sleep(2.5)

    assert_error_response(poll(polled, BACKGROUND), status=401, error_code="SESSION_IDLE_EXPIRED")
    assert_error_response(polled.me(), status=401, error_code="SESSION_IDLE_EXPIRED")
    assert_error_response(polled.refresh(), status=401, error_code="SESSION_IDLE_EXPIRED")
    assert poll(used, BACKGROUND).status_code == 200
    assert used.me().status_code == 200


@pytest.mark.parametrize("last_activity", [timedelta(minutes=31), None])
def test_an_idle_session_is_refused_and_a_request_does_not_revive_it(
    client: TestClient, integration_settings: Any, last_activity: timedelta | None
) -> None:
    signed = Signed(client, Staff())
    stale = None if last_activity is None else datetime.now(UTC) - last_activity
    _set_activity(integration_settings, signed.session_id, stale)

    response = signed.me()

    assert_error_response(response, status=401, error_code="SESSION_IDLE_EXPIRED")
    assert _activity(integration_settings, signed.session_id) == stale


def test_a_redis_error_on_the_activity_key_fails_the_request(client: TestClient) -> None:
    signed = Signed(client, Staff())

    class FailingStore:
        async def get(self, session_id: UUID) -> datetime | None:
            raise DependencyUnavailableError("redis")

        async def touch(self, session_id: UUID, *, at: datetime) -> bool:
            raise DependencyUnavailableError("redis")

    application: Any = client.app
    application.dependency_overrides[get_staff_activity_store] = FailingStore
    response = signed.me()
    application.dependency_overrides.pop(get_staff_activity_store, None)

    assert_error_response(response, status=503, error_code="DEPENDENCY_UNAVAILABLE")


def test_a_missing_or_garbage_bearer_is_invalid_token(client: TestClient) -> None:
    assert_error_response(client.get(ME), status=401, error_code="INVALID_TOKEN")
    assert_error_response(
        client.get(ME, headers=auth_headers("not-a-jwt")), status=401, error_code="INVALID_TOKEN"
    )


def test_a_suspended_staff_account_is_refused_on_the_next_request(client: TestClient) -> None:
    signed = Signed(client, Staff())
    set_user_role_and_status(
        client, signed.staff.user_id, role=UserRole.ADMIN, status=UserStatus.SUSPENDED
    )

    assert_error_response(signed.me(), status=401, error_code="INVALID_TOKEN")
    refreshed = signed.refresh()
    assert_error_response(refreshed, status=403, error_code="ACCOUNT_SUSPENDED")


# --- sign-out ---------------------------------------------------------------------------------------


def test_sign_out_revokes_the_session_and_clears_the_cookie(client: TestClient) -> None:
    signed = Signed(client, Staff())
    other = Signed(client, signed.staff)

    response = signed.sign_out()

    assert response.status_code == 200
    assert_matches_contract_schema(response.json(), "SuccessResponse")
    cleared = _cookie(response)[COOKIE]
    assert cleared.value == "" and cleared["max-age"] == "0" and cleared["path"] == "/v1/admin/auth"
    assert cleared["httponly"] is True and cleared["secure"] is True
    assert cleared["samesite"].lower() == "strict"
    by_id = {row.id: row for row in signed.staff.sessions()}
    assert by_id[signed.session_id].revoke_reason == "sign_out"
    assert by_id[other.session_id].revoked_at is None
    [event] = signed.staff.events("auth.session.revoked")
    assert event["session_id"] == str(signed.session_id) and event["reason"] == "sign_out"

    assert_error_response(signed.me(), status=401, error_code="SESSION_REVOKED")
    assert_error_response(signed.refresh(), status=401, error_code="SESSION_REVOKED")
    assert other.me().status_code == 200


def test_sign_out_needs_a_staff_bearer(client: TestClient) -> None:
    assert_error_response(client.post(SIGN_OUT), status=401, error_code="INVALID_TOKEN")


# --- token kinds (epic-2 X9, DEC-C10) -----------------------------------------------------------------


def test_a_staff_token_is_refused_on_app_routes_and_an_app_token_on_admin_routes(
    client: TestClient, integration_settings: Any
) -> None:
    signed = Signed(client, Staff())
    app_user = create_authenticated_user(client, integration_settings)

    assert_error_response(
        client.get("/v1/auth/sessions", headers=auth_headers(signed.access_token)),
        status=403,
        error_code="FORBIDDEN",
    )
    assert_error_response(
        client.post(
            "/v1/auth/sign-out",
            headers=auth_headers(signed.access_token),
            json={"scope": "this_device"},
        ),
        status=403,
        error_code="FORBIDDEN",
    )
    assert_error_response(
        client.get(ME, headers=auth_headers(app_user.access_token)),
        status=403,
        error_code="FORBIDDEN",
    )
    assert_error_response(
        client.post(SIGN_OUT, headers=auth_headers(app_user.access_token)),
        status=403,
        error_code="FORBIDDEN",
    )
    [row] = signed.staff.sessions()
    assert row.revoked_at is None
    assert signed.me().status_code == 200


def test_the_staff_refresh_token_is_refused_by_the_app_refresh_and_the_reverse(
    client: TestClient, integration_settings: Any
) -> None:
    signed = Signed(client, Staff())
    app_user = create_authenticated_user(client, integration_settings)

    app_refresh = client.post("/v1/auth/refresh", json={"refresh_token": signed.refresh_token})
    staff_refresh = signed.refresh(app_user.refresh_token)

    assert_error_response(app_refresh, status=401, error_code="REFRESH_TOKEN_INVALID")
    assert_error_response(staff_refresh, status=401, error_code="REFRESH_TOKEN_INVALID")
    [row] = signed.staff.sessions()
    assert row.revoked_at is None and row.previous_refresh_token_hash is None
    assert signed.me().status_code == 200
    assert (
        client.post("/v1/auth/refresh", json={"refresh_token": app_user.refresh_token}).status_code
        == 200
    )


# --- role guard on a served route ------------------------------------------------------------------------


def test_a_role_outside_the_route_list_is_forbidden_and_a_listed_role_passes(
    client: TestClient,
) -> None:
    application: Any = client.app

    async def super_admin_only(
        staff: Annotated[StaffPrincipal, Depends(require_staff_roles(StaffRole.SUPER_ADMIN))],
    ) -> dict[str, str]:
        return {"role": staff.role.value}

    application.add_api_route("/v1/admin/test-only/super-admin", super_admin_only, methods=["GET"])
    support = Signed(client, Staff("support"))
    root = Signed(client, Staff("super_admin"))

    forbidden = client.get(
        "/v1/admin/test-only/super-admin", headers=auth_headers(support.access_token)
    )
    allowed = client.get("/v1/admin/test-only/super-admin", headers=auth_headers(root.access_token))

    assert_error_response(forbidden, status=403, error_code="FORBIDDEN")
    assert allowed.status_code == 200 and allowed.json() == {"role": "super_admin"}


# --- refresh versus revoke (epic-2 X1) -----------------------------------------------------------------------


def test_a_revocation_that_lands_during_a_refresh_keeps_its_tombstone(
    client: TestClient, integration_settings: Any
) -> None:
    """Refresh commits, a concurrent revocation writes its tombstone, then the refresh's own
    cache invalidation runs: the tombstone must survive, so the revoked session answers
    SESSION_REVOKED from the next request even before the revocation commits."""
    signed = Signed(client, Staff())

    class RevocationLandsBeforeTheForget(RedisAccessStateStore):
        async def forget_sessions(self, session_ids) -> None:  # type: ignore[no-untyped-def]
            ids = list(session_ids)
            await self.mark_sessions_revoked(ids)
            await super().forget_sessions(ids)

    async def build_store() -> RevocationLandsBeforeTheForget:
        redis = Redis.from_url(integration_settings.redis_url, decode_responses=False)
        return RevocationLandsBeforeTheForget(
            redis, ttl_seconds=integration_settings.auth_access_state_cache_ttl_seconds
        )

    application: Any = client.app
    application.dependency_overrides[get_access_state_store] = build_store
    refreshed = signed.refresh()
    application.dependency_overrides.pop(get_access_state_store, None)

    assert refreshed.status_code == 200
    [row] = signed.staff.sessions()
    assert row.revoked_at is None, "the revocation has not committed yet"

    async def tombstone(redis: Redis) -> bytes | None:
        return await redis.get(f"auth:session:{signed.session_id}")

    assert _redis(integration_settings, tombstone) == b'{"revoked": true}'
    assert_error_response(
        signed.me(refreshed.json()["access_token"]), status=401, error_code="SESSION_REVOKED"
    )
