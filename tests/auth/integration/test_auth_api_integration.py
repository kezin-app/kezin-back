from typing import Any
from uuid import UUID, uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.outbox.models import OutboxEventModel
from app.modules.auth.infrastructure.sqlalchemy_models import AuthSessionModel
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    auth_headers,
    count_active_sessions,
    create_authenticated_user,
    device_payload,
    run_db_operation,
)

pytestmark = pytest.mark.integration


def _login(client: TestClient, email: str) -> str:
    response = client.post(
        "/v1/auth/login",
        json={"email": email, "device": device_payload()},
    )

    assert response.status_code == 202
    body = response.json()
    assert body["message"]
    assert body["otp_expires_in"] > 0
    return str(body["login_request_id"])


def _verify(client: TestClient, email: str, login_request_id: str, code: str) -> dict[str, str]:
    response = client.post(
        "/v1/auth/verify-email",
        json={"email": email, "code": code, "login_request_id": login_request_id},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["access_token"]
    assert body["refresh_token"]
    return {"access_token": str(body["access_token"]), "refresh_token": str(body["refresh_token"])}


def test_auth_flow_rotates_refresh_token_and_revokes_reused_token(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    if integration_settings.dev_otp_code is None:
        pytest.skip("Auth integration flow needs DEV_OTP_CODE in the test environment")

    email = f"integration-{uuid4().hex}@example.com"
    login_request_id = _login(integration_client, email)
    first_pair = _verify(
        integration_client, email, login_request_id, integration_settings.dev_otp_code
    )

    current_user_response = integration_client.get(
        "/v1/users/me",
        headers=auth_headers(first_pair["access_token"]),
    )
    assert current_user_response.status_code == 200
    current_user = current_user_response.json()
    assert current_user["email"] == email
    assert current_user["is_verified"] is True

    refresh_response = integration_client.post(
        "/v1/auth/refresh",
        json={"refresh_token": first_pair["refresh_token"]},
    )
    assert refresh_response.status_code == 200
    second_pair = refresh_response.json()
    # Rotation keeps the session (`sid`); within one second the access token may be identical.
    assert second_pair["refresh_token"] != first_pair["refresh_token"]

    active_sessions_response = integration_client.get(
        "/v1/auth/sessions",
        params={"is_active": True},
        headers=auth_headers(str(second_pair["access_token"])),
    )
    assert active_sessions_response.status_code == 200
    active_sessions = active_sessions_response.json()
    assert active_sessions["pagination"]["total_items"] == 1
    assert active_sessions["items"][0]["is_revoked"] is False

    reused_refresh_response = integration_client.post(
        "/v1/auth/refresh",
        json={"refresh_token": first_pair["refresh_token"]},
    )
    assert_error_response(reused_refresh_response, status=401, error_code="INVALID_REFRESH_TOKEN")

    revoked_access_response = integration_client.get(
        "/v1/users/me",
        headers=auth_headers(str(second_pair["access_token"])),
    )
    assert_error_response(revoked_access_response, status=401, error_code="SESSION_REVOKED")


def test_login_validation_error_is_localized_at_api_boundary(
    integration_client: TestClient,
) -> None:
    response = integration_client.post(
        "/v1/auth/login",
        headers={"Accept-Language": "ru"},
        json={"email": "not-an-email", "device": device_payload("invalid-email-device")},
    )

    body = assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert body["message"] == "Ошибка валидации"
    assert body["details"]["type"] == "inline"
    assert body["details"]["field_errors"][0]["field_name"] == "email"


def test_verify_email_rejects_invalid_and_reused_otp_requests(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    if integration_settings.dev_otp_code is None:
        pytest.skip("Auth integration flow needs DEV_OTP_CODE in the test environment")

    email = f"verify-{uuid4().hex}@example.com"
    login_request_id = _login(integration_client, email)
    invalid_code = "999999" if integration_settings.dev_otp_code == "000000" else "000000"

    invalid_response = integration_client.post(
        "/v1/auth/verify-email",
        json={"email": email, "code": invalid_code, "login_request_id": login_request_id},
    )
    invalid_body = assert_error_response(invalid_response, status=400, error_code="INVALID_OTP")
    assert invalid_body["details"]["attempts_left"] == integration_settings.otp_max_attempts - 1

    _verify(integration_client, email, login_request_id, integration_settings.dev_otp_code)

    reused_response = integration_client.post(
        "/v1/auth/verify-email",
        json={
            "email": email,
            "code": integration_settings.dev_otp_code,
            "login_request_id": login_request_id,
        },
    )
    assert_error_response(reused_response, status=410, error_code="LOGIN_REQUEST_ALREADY_USED")


def test_verify_email_rejects_unknown_login_request(integration_client: TestClient) -> None:
    response = integration_client.post(
        "/v1/auth/verify-email",
        json={
            "email": "unknown-login-request@example.com",
            "code": "111111",
            "login_request_id": "req_missing",
        },
    )

    assert_error_response(response, status=400, error_code="INVALID_LOGIN_REQUEST")


def test_refresh_rejects_unknown_token(integration_client: TestClient) -> None:
    response = integration_client.post("/v1/auth/refresh", json={"refresh_token": "not-a-token"})

    assert_error_response(response, status=401, error_code="INVALID_REFRESH_TOKEN")


def test_protected_auth_endpoints_require_authorization(integration_client: TestClient) -> None:
    responses = [
        integration_client.get("/v1/auth/sessions"),
        integration_client.delete("/v1/auth/sessions"),
        integration_client.patch("/v1/auth/device/notifications", json={}),
        integration_client.post("/v1/auth/logout"),
    ]

    for response in responses:
        assert_error_response(response, status=401, error_code="INVALID_TOKEN")


def test_session_endpoints_and_device_notifications_work_with_real_persistence(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)

    list_response = integration_client.get(
        "/v1/auth/sessions",
        headers=auth_headers(user.access_token),
    )
    assert list_response.status_code == 200
    sessions_body = list_response.json()
    assert sessions_body["pagination"]["total_items"] == 1
    session_id = sessions_body["items"][0]["id"]

    notifications_response = integration_client.patch(
        "/v1/auth/device/notifications",
        headers=auth_headers(user.access_token),
        json={"push_provider": "firebase", "push_token": "integration-push-token"},
    )
    assert notifications_response.status_code == 200
    assert notifications_response.json() == {}

    revoke_session_response = integration_client.delete(
        f"/v1/auth/sessions/{session_id}",
        headers=auth_headers(user.access_token),
    )
    assert revoke_session_response.status_code == 200
    assert revoke_session_response.json()["message"]

    already_revoked_response = integration_client.delete(
        f"/v1/auth/sessions/{session_id}",
        headers=auth_headers(user.access_token),
    )
    assert_error_response(already_revoked_response, status=401, error_code="SESSION_REVOKED")

    revoked_access_response = integration_client.get(
        "/v1/users/me",
        headers=auth_headers(user.access_token),
    )
    assert_error_response(revoked_access_response, status=401, error_code="SESSION_REVOKED")


def _revoked_sessions(user_id: UUID) -> list[tuple[UUID, str | None]]:
    async def query(session) -> list[tuple[UUID, str | None]]:
        result = await session.execute(
            select(AuthSessionModel.id, AuthSessionModel.revoke_reason)
            .where(
                AuthSessionModel.user_id == user_id,
                AuthSessionModel.revoked_at.is_not(None),
            )
            .order_by(AuthSessionModel.id)
        )
        return [(row.id, row.revoke_reason) for row in result]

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


def _assert_revoked(
    client: TestClient, user_id: UUID, access_tokens: list[str], reason: str
) -> None:
    for access_token in access_tokens:
        response = client.get("/v1/users/me", headers=auth_headers(access_token))
        assert_error_response(response, status=401, error_code="SESSION_REVOKED")
    revoked = _revoked_sessions(user_id)
    assert len(revoked) == len(access_tokens)
    assert {revoke_reason for _, revoke_reason in revoked} == {reason}
    events = _revoked_events(user_id)
    assert [event["session_id"] for event in events] == [str(sid) for sid, _ in revoked]
    assert {event["reason"] for event in events} == {reason}


def _second_session(client: TestClient, integration_settings: Any, email: str) -> str:
    login_request_id = _login(client, email)
    return _verify(client, email, login_request_id, integration_settings.dev_otp_code)[
        "access_token"
    ]


def test_revoke_all_sessions_and_logout_revoke_access(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    first_user = create_authenticated_user(integration_client, integration_settings)
    second_token = _second_session(integration_client, integration_settings, first_user.email)
    # Both sessions are cached as active before the revocation.
    for token in (first_user.access_token, second_token):
        assert (
            integration_client.get("/v1/users/me", headers=auth_headers(token)).status_code == 200
        )
    assert count_active_sessions(integration_client, first_user.id) == 2

    revoke_all_response = integration_client.delete(
        "/v1/auth/sessions",
        headers=auth_headers(first_user.access_token),
    )
    assert revoke_all_response.status_code == 200
    assert count_active_sessions(integration_client, first_user.id) == 0
    _assert_revoked(
        integration_client, first_user.id, [first_user.access_token, second_token], "sign_out"
    )

    second_user = create_authenticated_user(integration_client, integration_settings)
    assert (
        integration_client.get(
            "/v1/users/me", headers=auth_headers(second_user.access_token)
        ).status_code
        == 200
    )
    logout_response = integration_client.post(
        "/v1/auth/logout",
        headers=auth_headers(second_user.access_token),
    )
    assert logout_response.status_code == 200
    assert count_active_sessions(integration_client, second_user.id) == 0
    _assert_revoked(integration_client, second_user.id, [second_user.access_token], "sign_out")


def test_revoking_another_session_by_id_revokes_it_with_its_reason(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)
    other_token = _second_session(integration_client, integration_settings, user.email)
    assert (
        integration_client.get("/v1/users/me", headers=auth_headers(other_token)).status_code == 200
    )
    other_session_id = jwt.decode(
        other_token,
        integration_settings.jwt_secret_key,
        algorithms=[integration_settings.jwt_algorithm],
    )["sid"]

    response = integration_client.delete(
        f"/v1/auth/sessions/{other_session_id}",
        headers=auth_headers(user.access_token),
    )

    assert response.status_code == 200
    _assert_revoked(integration_client, user.id, [other_token], "revoked_by_user")
    assert (
        integration_client.get("/v1/users/me", headers=auth_headers(user.access_token)).status_code
        == 200
    )


def test_revoke_unknown_session_returns_not_found(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)

    response = integration_client.delete(
        f"/v1/auth/sessions/{uuid4()}",
        headers=auth_headers(user.access_token),
    )

    assert_error_response(response, status=404, error_code="SESSION_NOT_FOUND")
