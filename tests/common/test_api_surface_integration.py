from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import uuid4

import jwt
import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from app.common.authorization.entities import CurrentPrincipal
from app.common.authorization.enums import UserRole
from app.core.authentication import require_roles
from app.modules.auth.domain.rules.otp import OTP_ATTEMPTS
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, create_authenticated_user

pytestmark = pytest.mark.integration


def _expired_access_token(settings: Any) -> str:
    now = int(datetime.now(UTC).timestamp())
    return jwt.encode(
        {
            "sub": str(uuid4()),
            "sid": str(uuid4()),
            "kind": "app",
            "role": "user",
            "scope": "full",
            "ver": 1,
            "iat": now - 1200,
            "exp": now - 300,
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )


def test_versioned_route_serves_an_authenticated_request(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)

    response = integration_client.get("/v1/users/me", headers=auth_headers(user.access_token))

    assert response.status_code == 200
    assert response.json()["user_id"] == str(user.id)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/auth/sms-code"),
        ("GET", "/users/me"),
        ("GET", "/v1"),
        ("GET", "/v1/nope"),
        ("GET", "/v2/users/me"),
        ("GET", "/uploads/missing.png"),
    ],
)
def test_path_outside_the_served_surface_returns_route_not_found(
    integration_client: TestClient,
    method: str,
    path: str,
) -> None:
    response = integration_client.request(
        method,
        path,
        json={"phone": "+77010000000"},
    )

    body = assert_error_response(response, status=404, error_code="ROUTE_NOT_FOUND")
    assert body["message"] == "Не найдено"


def test_wrong_method_on_a_versioned_route_returns_method_not_allowed(
    integration_client: TestClient,
) -> None:
    response = integration_client.delete("/v1/auth/sms-code")

    assert_error_response(response, status=405, error_code="METHOD_NOT_ALLOWED")


@pytest.mark.parametrize(
    "path",
    ["/health", "/health/ready", "/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"],
)
def test_system_paths_stay_at_the_root(integration_client: TestClient, path: str) -> None:
    assert integration_client.get(path).status_code == 200
    assert integration_client.get(f"/v1{path}").status_code == 404


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": ""},
        {"Authorization": "Bearer"},
        {"Authorization": "Basic dXNlcjpwYXNzd29yZA=="},
        {"Authorization": "Bearer not-a-token"},
    ],
)
def test_missing_or_malformed_token_returns_invalid_token(
    integration_client: TestClient,
    headers: dict[str, str],
) -> None:
    response = integration_client.get("/v1/users/me", headers=headers)

    assert_error_response(response, status=401, error_code="INVALID_TOKEN")


def test_expired_token_returns_token_expired(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    response = integration_client.get(
        "/v1/users/me",
        headers=auth_headers(_expired_access_token(integration_settings)),
    )

    assert_error_response(response, status=401, error_code="TOKEN_EXPIRED")


def test_role_check_failure_returns_forbidden(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    application = integration_client.app
    assert isinstance(application, FastAPI)
    router = APIRouter(prefix="/api-surface-tests")

    @router.get("/admin-only")
    async def admin_only(
        principal: Annotated[
            CurrentPrincipal, Depends(require_roles(UserRole.ADMIN, UserRole.SUPER_ADMIN))
        ],
    ) -> dict[str, str]:
        return {"user_id": str(principal.user_id)}

    routes_before = list(application.router.routes)
    application.include_router(router, prefix="/v1")
    try:
        user = create_authenticated_user(integration_client, integration_settings)
        response = integration_client.get(
            "/v1/api-surface-tests/admin-only", headers=auth_headers(user.access_token)
        )
    finally:
        application.router.routes[:] = routes_before

    assert_error_response(response, status=403, error_code="FORBIDDEN")


def test_registered_module_code_keeps_its_status_and_typed_context(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    if integration_settings.dev_otp_code in (None, "999999"):
        pytest.skip("Needs DEV_OTP_CODE (not 999999) in the test environment")
    requested = integration_client.post(
        "/v1/auth/sms-code",
        headers={"X-Client-Instance": f"synthetic-instance-{uuid4().hex[:16]}"},
        json={"phone": f"+7701{uuid4().int % 10**7:07d}"},
    )
    assert requested.status_code == 202, requested.text

    response = integration_client.post(
        "/v1/auth/sms-code/verify",
        headers={"Accept-Language": "en"},
        json={
            "otp_request_id": requested.json()["otp_request_id"],
            "code": "999999",
            "device": {"platform": "android", "device_label": "Pixel 9"},
        },
    )

    body = assert_error_response(response, status=400, error_code="OTP_CODE_INVALID")
    assert body == {
        "message": "Wrong code. Try again",
        "code": 400,
        "details": {
            "type": "inline",
            "status_code": 400,
            "error_code": "OTP_CODE_INVALID",
            "attempts_left": OTP_ATTEMPTS - 1,
            "field_errors": [{"field_name": "code", "message": "Wrong code. Try again"}],
        },
    }


@pytest.mark.parametrize(
    ("headers", "message"),
    [
        ({}, "Недействительный токен"),
        ({"Accept-Language": "fr"}, "Недействительный токен"),
        ({"Accept-Language": "kk"}, "Токен жарамсыз"),
        ({"Accept-Language": "en-US"}, "Invalid token"),
    ],
)
def test_message_language_follows_accept_language_with_russian_fallback(
    integration_client: TestClient,
    headers: dict[str, str],
    message: str,
) -> None:
    response = integration_client.get("/v1/users/me", headers=headers)

    body = assert_error_response(response, status=401, error_code="INVALID_TOKEN")
    assert body["message"] == message


def test_success_message_falls_back_to_russian(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)

    response = integration_client.post(
        "/v1/auth/sign-out",
        headers=auth_headers(user.access_token),
        json={"scope": "this_device"},
    )

    assert response.status_code == 200
    assert response.json()["message"] == "Вы вышли из аккаунта"


def test_request_body_above_the_limit_returns_payload_too_large(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)
    oversized_avatar = b"x" * (integration_settings.max_request_body_bytes + 1)

    response = integration_client.put(
        "/v1/users/me/avatar",
        headers=auth_headers(user.access_token),
        files={"avatar": ("avatar.png", oversized_avatar, "image/png")},
    )

    assert_error_response(response, status=413, error_code="PAYLOAD_TOO_LARGE")
