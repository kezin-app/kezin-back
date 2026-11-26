"""Refresh, sign-out and the sessions list against the stack (story 2-3 matrix).

Users sign in through the template e-mail sign-in until story 9; the operations under test are
the contract's `auth_refresh_token`, `auth_sign_out`, `auth_list_sessions` and
`auth_revoke_session`.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.common.authorization.enums import UserRole, UserStatus
from app.core.outbox.models import OutboxEventModel
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import AuthSessionModel
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    auth_headers,
    count_active_sessions,
    device_payload,
    get_user_id_by_email,
    run_db_operation,
    set_user_role_and_status,
)

pytestmark = pytest.mark.integration

REFRESH_LOGGER = "app.modules.auth.application.use_cases.refresh_token"
SESSION_ITEM_FIELDS = {
    "session_id",
    "platform",
    "device_label",
    "app_version",
    "created_at",
    "last_active_at",
    "is_current",
}


@dataclass(frozen=True)
class Device:
    """One signed-in device of a user."""

    session_id: UUID
    access_token: str
    refresh_token: str


class Account:
    def __init__(self, client: TestClient, settings: Any) -> None:
        if settings.dev_otp_code is None:
            pytest.skip("Session integration tests need DEV_OTP_CODE in the test environment")
        self.client = client
        self.settings = settings
        self.email = f"sessions-{uuid4().hex}@example.com"
        self.devices: list[Device] = []
        self.sign_in()
        self.user_id = get_user_id_by_email(client, self.email)

    def sign_in(self) -> Device:
        login = self.client.post(
            "/v1/auth/login", json={"email": self.email, "device": device_payload()}
        )
        assert login.status_code == 202
        verify = self.client.post(
            "/v1/auth/verify-email",
            json={
                "email": self.email,
                "code": self.settings.dev_otp_code,
                "login_request_id": login.json()["login_request_id"],
            },
        )
        assert verify.status_code == 200
        body = verify.json()
        device = Device(
            session_id=UUID(self._claims(body["access_token"])["sid"]),
            access_token=body["access_token"],
            refresh_token=body["refresh_token"],
        )
        self.devices.append(device)
        return device

    def set_status(self, status: UserStatus) -> None:
        set_user_role_and_status(self.client, self.email, role=UserRole.USER, status=status)

    def ban(self) -> Device:
        """Ban the account and refresh the first device into its restricted session (the
        status change bumps `authorization_version`, so the old access token is stale)."""
        self.set_status(UserStatus.BLOCKED)
        response = self.refresh(self.devices[0].refresh_token)
        assert response.status_code == 200
        assert response.json()["session_scope"] == "account_restricted"
        tokens = response.json()["tokens"]
        device = Device(self.devices[0].session_id, tokens["access_token"], tokens["refresh_token"])
        self.devices[0] = device
        return device

    def refresh(self, refresh_token: str, *, language: str = "en") -> httpx.Response:
        return self.client.post(
            "/v1/auth/refresh",
            headers={"Accept-Language": language},
            json={"refresh_token": refresh_token},
        )

    def sign_out(self, device: Device, scope: str, *, language: str = "en") -> httpx.Response:
        return self.client.post(
            "/v1/auth/sign-out",
            headers={**auth_headers(device.access_token), "Accept-Language": language},
            json={"scope": scope},
        )

    def list_sessions(self, device: Device, **params: Any) -> httpx.Response:
        return self.client.get(
            "/v1/auth/sessions", headers=auth_headers(device.access_token), params=params
        )

    def revoke(self, device: Device, session_id: UUID, *, language: str = "en") -> httpx.Response:
        return self.client.delete(
            f"/v1/auth/sessions/{session_id}",
            headers={**auth_headers(device.access_token), "Accept-Language": language},
        )

    def me(self, access_token: str) -> httpx.Response:
        return self.client.get("/v1/users/me", headers=auth_headers(access_token))

    def _claims(self, access_token: str) -> dict[str, Any]:
        return jwt.decode(
            access_token,
            self.settings.jwt_secret_key,
            algorithms=[self.settings.jwt_algorithm],
        )


@pytest.fixture()
def account(integration_client: TestClient, integration_settings: Any) -> Account:
    return Account(integration_client, integration_settings)


def _rows(user_id: UUID) -> dict[UUID, AuthSessionModel]:
    async def query(session) -> dict[UUID, AuthSessionModel]:
        result = await session.execute(
            select(AuthSessionModel).where(AuthSessionModel.user_id == user_id)
        )
        return {row.id: row for row in result.scalars()}

    return run_db_operation(query)


def _revoked_events(user_id: UUID) -> list[dict[str, Any]]:
    async def query(session) -> list[dict[str, Any]]:
        result = await session.execute(
            select(OutboxEventModel.payload)
            .where(OutboxEventModel.name == "auth.session.revoked")
            .order_by(OutboxEventModel.aggregate_id)
        )
        return [dict(payload) for payload in result.scalars() if payload["user_id"] == str(user_id)]

    return run_db_operation(query)


def _update_session(session_id: UUID, **values: Any) -> None:
    async def command(session) -> None:
        await session.execute(
            update(AuthSessionModel).where(AuthSessionModel.id == session_id).values(**values)
        )
        await session.commit()

    run_db_operation(command)


def _set_expires_at(session_id: UUID, expires_at: datetime) -> None:
    _update_session(session_id, expires_at=expires_at)


# --- refresh ---------------------------------------------------------------------------------


def test_refresh_rotates_the_token_and_returns_the_contract_body(account: Account) -> None:
    device = account.devices[0]
    before = _rows(account.user_id)[device.session_id]

    response = account.refresh(device.refresh_token)

    assert response.status_code == 200
    body = response.json()
    assert_matches_contract_schema(body, "AuthRefreshResponse")
    assert body["session_scope"] == "full"
    assert body["account_restriction"] is None
    assert body["consent_required"] is False
    tokens = body["tokens"]
    assert tokens["token_type"] == "bearer"
    assert tokens["refresh_token"] != device.refresh_token
    assert account._claims(tokens["access_token"])["sid"] == str(device.session_id)
    row = _rows(account.user_id)[device.session_id]
    assert row.previous_refresh_token_hash == before.refresh_token_hash
    assert row.refresh_token_hash != before.refresh_token_hash
    assert row.expires_at > before.expires_at
    assert row.last_active_at >= before.last_active_at
    assert datetime.fromisoformat(tokens["refresh_expires_at"]) == row.expires_at
    assert account.me(tokens["access_token"]).status_code == 200


def test_refresh_follows_a_ban_and_a_restore(account: Account) -> None:
    device = account.devices[0]
    account.set_status(UserStatus.BLOCKED)

    banned = account.refresh(device.refresh_token)

    assert banned.status_code == 200
    body = banned.json()
    assert_matches_contract_schema(body, "AuthRefreshResponse")
    assert body["session_scope"] == "account_restricted"
    assert body["account_restriction"] == {
        "status": "banned",
        "blocked_until": None,
        "status_reason": "Kezin rules were violated",
        "appeal_case_id": None,
    }
    restricted_token = body["tokens"]["access_token"]
    assert account._claims(restricted_token)["scope"] == "account_restricted"
    assert_error_response(
        account.client.get("/v1/users/me/profile", headers=auth_headers(restricted_token)),
        status=403,
        error_code="ACCOUNT_BANNED",
    )

    account.set_status(UserStatus.ACTIVE)
    restored = account.refresh(body["tokens"]["refresh_token"])

    assert restored.status_code == 200
    assert restored.json()["session_scope"] == "full"
    assert restored.json()["account_restriction"] is None
    assert _rows(account.user_id)[device.session_id].scope == "full"


def test_restriction_reason_is_localized(account: Account) -> None:
    account.set_status(UserStatus.BLOCKED)

    response = account.refresh(account.devices[0].refresh_token, language="ru")

    assert response.status_code == 200
    assert response.json()["account_restriction"]["status_reason"] == "Нарушены правила Kezin"


def test_reused_refresh_token_revokes_the_session_and_logs_it(
    account: Account, caplog: pytest.LogCaptureFixture
) -> None:
    device = account.devices[0]
    rotated = account.refresh(device.refresh_token).json()["tokens"]

    with caplog.at_level(logging.WARNING, logger=REFRESH_LOGGER):
        reused = account.refresh(device.refresh_token)

    assert_error_response(reused, status=401, error_code="REFRESH_TOKEN_INVALID")
    row = _rows(account.user_id)[device.session_id]
    assert row.revoke_reason == "token_reuse"
    assert row.revoked_by_session_id is None
    (event,) = _revoked_events(account.user_id)
    assert event["reason"] == "token_reuse"
    assert event["session_id"] == str(device.session_id)
    (record,) = [r for r in caplog.records if r.name == REFRESH_LOGGER]
    assert record.levelno == logging.WARNING
    assert str(device.session_id) in record.getMessage()
    assert device.refresh_token not in caplog.text
    assert_error_response(
        account.me(rotated["access_token"]), status=401, error_code="SESSION_REVOKED"
    )
    assert_error_response(
        account.refresh(rotated["refresh_token"]), status=401, error_code="SESSION_REVOKED"
    )


def test_concurrent_refreshes_with_one_token_answer_one_pair_and_revoke_the_session(
    account: Account,
) -> None:
    device = account.devices[0]
    barrier = Barrier(2)

    def refresh() -> httpx.Response:
        barrier.wait()
        return account.refresh(device.refresh_token)

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: refresh(), range(2)))

    assert sorted(response.status_code for response in responses) == [200, 401]
    (failed,) = [response for response in responses if response.status_code == 401]
    assert_error_response(failed, status=401, error_code="REFRESH_TOKEN_INVALID")
    assert _rows(account.user_id)[device.session_id].revoke_reason == "token_reuse"
    (succeeded,) = [response for response in responses if response.status_code == 200]
    issued = succeeded.json()["tokens"]
    assert_error_response(
        account.refresh(issued["refresh_token"]), status=401, error_code="SESSION_REVOKED"
    )
    assert_error_response(
        account.me(issued["access_token"]), status=401, error_code="SESSION_REVOKED"
    )


def test_unknown_refresh_token_is_invalid(integration_client: TestClient) -> None:
    response = integration_client.post("/v1/auth/refresh", json={"refresh_token": "not-a-token"})

    assert_error_response(response, status=401, error_code="REFRESH_TOKEN_INVALID")


def test_refresh_after_thirty_one_idle_days_is_session_expired(account: Account) -> None:
    device = account.devices[0]
    _set_expires_at(device.session_id, datetime.now(UTC) - timedelta(days=1))

    response = account.refresh(device.refresh_token)

    assert_error_response(response, status=401, error_code="SESSION_EXPIRED")


def test_refresh_of_a_deletion_pending_account_is_refused(account: Account) -> None:
    account.set_status(UserStatus.DELETION_REQUESTED)

    response = account.refresh(account.devices[0].refresh_token)

    assert_error_response(response, status=403, error_code="ACCOUNT_DELETION_PENDING")


def test_refresh_validates_the_body(integration_client: TestClient) -> None:
    for body in ({}, {"refresh_token": ""}, {"refresh_token": "x", "extra": 1}):
        response = integration_client.post("/v1/auth/refresh", json=body)
        assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


# --- sign-out --------------------------------------------------------------------------------


def test_sign_out_on_all_devices_signs_the_other_device_out(account: Account) -> None:
    first = account.devices[0]
    second = account.sign_in()
    assert account.me(second.access_token).status_code == 200  # cached as active

    response = account.sign_out(first, "all_devices")

    assert response.status_code == 200
    assert_matches_contract_schema(response.json(), "SuccessResponse")
    assert_error_response(
        account.refresh(second.refresh_token), status=401, error_code="SESSION_REVOKED"
    )
    assert_error_response(account.me(second.access_token), status=401, error_code="SESSION_REVOKED")
    events = _revoked_events(account.user_id)
    assert len(events) == 2
    assert sorted(event["session_id"] for event in events) == sorted(
        str(device.session_id) for device in (first, second)
    )
    assert {event["reason"] for event in events} == {"sign_out"}
    assert {event["revoked_by_session_id"] for event in events} == {str(first.session_id)}
    rows = _rows(account.user_id)
    assert {row.revoked_by_session_id for row in rows.values()} == {first.session_id}
    assert count_active_sessions(account.client, account.user_id) == 0


def test_sign_out_on_this_device_keeps_the_other_device(account: Account) -> None:
    first = account.devices[0]
    second = account.sign_in()

    response = account.sign_out(first, "this_device")

    assert response.status_code == 200
    assert_error_response(account.me(first.access_token), status=401, error_code="SESSION_REVOKED")
    assert account.me(second.access_token).status_code == 200
    row = _rows(account.user_id)[first.session_id]
    assert row.revoke_reason == "sign_out"
    assert row.revoked_by_session_id is None
    (event,) = _revoked_events(account.user_id)
    assert event["session_id"] == str(first.session_id)


def test_banned_user_signs_out_of_every_device(account: Account) -> None:
    second = account.sign_in()
    restricted = account.ban()

    response = account.sign_out(restricted, "all_devices")

    assert response.status_code == 200
    assert count_active_sessions(account.client, account.user_id) == 0
    assert len(_revoked_events(account.user_id)) == 2
    assert_error_response(
        account.refresh(second.refresh_token), status=401, error_code="SESSION_REVOKED"
    )


def test_sign_out_validates_the_scope(account: Account) -> None:
    response = account.sign_out(account.devices[0], "everywhere")

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert count_active_sessions(account.client, account.user_id) == 1


# --- sessions list ---------------------------------------------------------------------------


def test_sessions_list_has_the_active_sessions_and_marks_the_current_one(
    account: Account,
) -> None:
    first = account.devices[0]
    second = account.sign_in()
    third = account.sign_in()
    account.sign_out(third, "this_device")

    response = account.list_sessions(first)

    assert response.status_code == 200
    body = response.json()
    assert_matches_contract_schema(body, "AuthSessionPageResponse")
    assert body["pagination"]["total_items"] == 2
    items = {UUID(item["session_id"]): item for item in body["items"]}
    assert set(items) == {first.session_id, second.session_id}
    assert items[first.session_id]["is_current"] is True
    assert items[second.session_id]["is_current"] is False
    for item in body["items"]:
        assert set(item) == SESSION_ITEM_FIELDS
        assert item["platform"] == "ios"
        assert item["device_label"] == "iPhone 15"
        assert item["app_version"] == "1.0.0"


def test_sessions_list_sorts_and_pages(account: Account) -> None:
    first = account.devices[0]
    second = account.sign_in()

    ascending = account.list_sessions(first, sort_key="created_at", sorting_method="asc").json()
    descending = account.list_sessions(first, sort_key="last_active_at", limit=1).json()

    assert [item["session_id"] for item in ascending["items"]] == [
        str(first.session_id),
        str(second.session_id),
    ]
    assert len(descending["items"]) == 1
    assert descending["pagination"]["total_items"] == 2
    assert descending["pagination"]["has_next"] is True


def test_sessions_list_refuses_another_sort_key(account: Account) -> None:
    response = account.list_sessions(account.devices[0], sort_key="platform")

    assert_error_response(response, status=422, error_code="INVALID_SORT_KEY")


def test_banned_user_lists_the_sessions(account: Account) -> None:
    restricted = account.ban()

    response = account.list_sessions(restricted)

    assert response.status_code == 200
    assert response.json()["pagination"]["total_items"] == 1


def test_sessions_list_shows_no_expired_session(account: Account) -> None:
    first = account.devices[0]
    second = account.sign_in()
    _set_expires_at(second.session_id, datetime.now(UTC) - timedelta(minutes=1))

    body = account.list_sessions(first).json()

    assert [item["session_id"] for item in body["items"]] == [str(first.session_id)]


# --- ending one session ----------------------------------------------------------------------


def test_revoking_another_session_signs_that_device_out(account: Account) -> None:
    first = account.devices[0]
    second = account.sign_in()
    assert account.me(second.access_token).status_code == 200

    response = account.revoke(first, second.session_id)

    assert response.status_code == 200
    assert_matches_contract_schema(response.json(), "SuccessResponse")
    assert_error_response(account.me(second.access_token), status=401, error_code="SESSION_REVOKED")
    assert account.me(first.access_token).status_code == 200
    row = _rows(account.user_id)[second.session_id]
    assert row.revoke_reason == "revoked_by_user"
    assert row.revoked_by_session_id == first.session_id
    (event,) = _revoked_events(account.user_id)
    assert event["reason"] == "revoked_by_user"
    assert event["revoked_by_session_id"] == str(first.session_id)


def test_revoking_the_current_session_equals_sign_out_on_this_device(account: Account) -> None:
    device = account.devices[0]

    response = account.revoke(device, device.session_id)

    assert response.status_code == 200
    row = _rows(account.user_id)[device.session_id]
    assert row.revoke_reason == "sign_out"
    assert row.revoked_by_session_id is None
    assert_error_response(account.me(device.access_token), status=401, error_code="SESSION_REVOKED")


def test_revoking_a_foreign_or_unknown_session_is_not_found(
    account: Account, integration_client: TestClient, integration_settings: Any
) -> None:
    other = Account(integration_client, integration_settings)

    for session_id in (other.devices[0].session_id, uuid4()):
        response = account.revoke(account.devices[0], session_id)
        assert_error_response(response, status=404, error_code="SESSION_NOT_FOUND")

    assert count_active_sessions(integration_client, other.user_id) == 1
    assert other.me(other.devices[0].access_token).status_code == 200


def test_banned_user_ends_another_session(account: Account) -> None:
    second = account.sign_in()
    restricted = account.ban()

    response = account.revoke(restricted, second.session_id)

    assert response.status_code == 200
    assert count_active_sessions(account.client, account.user_id) == 1


def test_session_operations_require_a_bearer_token(integration_client: TestClient) -> None:
    responses = [
        integration_client.post("/v1/auth/sign-out", json={"scope": "this_device"}),
        integration_client.get("/v1/auth/sessions"),
        integration_client.delete(f"/v1/auth/sessions/{uuid4()}"),
    ]

    for response in responses:
        assert_error_response(response, status=401, error_code="INVALID_TOKEN")


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/v1/auth/logout"),
        ("DELETE", "/v1/auth/sessions"),
    ],
)
def test_template_sign_out_routes_are_gone(account: Account, method: str, path: str) -> None:
    response = account.client.request(
        method, path, headers=auth_headers(account.devices[0].access_token)
    )

    assert response.status_code in (404, 405)
    assert count_active_sessions(account.client, account.user_id) == 1


@pytest.mark.parametrize(
    ("language", "signed_out", "session_ended"),
    [
        ("en", "You have signed out", "Session ended"),
        ("ru", "Вы вышли из аккаунта", "Сессия завершена"),
    ],
)
def test_sign_out_and_revoke_answer_a_localized_message(
    account: Account, language: str, signed_out: str, session_ended: str
) -> None:
    first = account.devices[0]
    second = account.sign_in()

    revoked = account.revoke(first, second.session_id, language=language)
    signed = account.sign_out(first, "this_device", language=language)

    assert revoked.status_code == 200
    assert revoked.json() == {"message": session_ended}
    assert signed.status_code == 200
    assert signed.json() == {"message": signed_out}


def test_sign_out_on_all_devices_leaves_expired_and_staff_sessions_alone(account: Account) -> None:
    first = account.devices[0]
    expired = account.sign_in()
    staff = account.sign_in()
    _set_expires_at(expired.session_id, datetime.now(UTC) - timedelta(minutes=1))
    _update_session(staff.session_id, kind="staff")

    assert account.sign_out(first, "all_devices").status_code == 200

    rows = _rows(account.user_id)
    assert rows[expired.session_id].revoked_at is None
    assert rows[staff.session_id].revoked_at is None
    assert [event["session_id"] for event in _revoked_events(account.user_id)] == [
        str(first.session_id)
    ]


def test_staff_sessions_are_neither_listed_nor_revocable(account: Account) -> None:
    first = account.devices[0]
    staff = account.sign_in()
    _update_session(staff.session_id, kind="staff")

    body = account.list_sessions(first).json()
    revoke = account.revoke(first, staff.session_id)

    assert [item["session_id"] for item in body["items"]] == [str(first.session_id)]
    assert_error_response(revoke, status=404, error_code="SESSION_NOT_FOUND")
    assert _rows(account.user_id)[staff.session_id].revoked_at is None


@pytest.mark.parametrize("sorting_method", ["asc", "desc"])
def test_sessions_with_one_sort_value_are_ordered_by_id_in_the_same_direction(
    account: Account, sorting_method: str
) -> None:
    first = account.devices[0]
    devices = [first, account.sign_in(), account.sign_in()]
    created_at = datetime.now(UTC) - timedelta(hours=1)
    for device in devices:
        _update_session(device.session_id, created_at=created_at)

    body = account.list_sessions(first, sorting_method=sorting_method).json()

    ids = sorted(str(device.session_id) for device in devices)
    expected = ids if sorting_method == "asc" else ids[::-1]
    assert [item["session_id"] for item in body["items"]] == expected
