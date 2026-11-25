"""Template e-mail sign-in (`/v1/auth/login`, `/v1/auth/verify-email`; removed in story 9)."""

from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, create_authenticated_user, device_payload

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


def test_device_notifications_accept_an_authenticated_session(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)

    response = integration_client.patch(
        "/v1/auth/device/notifications",
        headers=auth_headers(user.access_token),
        json={"push_provider": "firebase", "push_token": "integration-push-token"},
    )

    assert response.status_code == 200
    assert response.json() == {}


def test_device_notifications_require_a_bearer_token(integration_client: TestClient) -> None:
    response = integration_client.patch("/v1/auth/device/notifications", json={})

    assert_error_response(response, status=401, error_code="INVALID_TOKEN")
