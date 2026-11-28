from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.modules.users.domain.enums import UserRole, UserStatus
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    auth_headers,
    create_authenticated_user,
)

pytestmark = pytest.mark.integration


def test_protected_user_endpoints_require_authorization(integration_client: TestClient) -> None:
    user_id = uuid4()
    responses = [
        integration_client.get("/v1/users/me"),
        integration_client.get(f"/v1/users/{user_id}"),
        integration_client.get("/v1/users/me/profile"),
        integration_client.patch("/v1/users/me/profile", json={"display_name": "Aigerim"}),
        integration_client.put("/v1/users/me/commercial", json={"is_commercial": True}),
    ]

    for response in responses:
        assert_error_response(response, status=401, error_code="INVALID_TOKEN")


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("PATCH", "/v1/users/{user_id}/status", {"status": "banned"}),
        ("PATCH", "/v1/users/{user_id}/role", {"role": "admin"}),
        ("POST", "/v1/users/{user_id}/approve-deletion-request", None),
        ("POST", "/v1/users/me/delete-request", None),
        ("GET", "/v1/users/{user_id}/profile", None),
        ("GET", "/v1/users", None),
        ("PUT", "/v1/users/me/avatar", None),
        ("DELETE", "/v1/users/me/avatar", None),
    ],
)
def test_removed_template_routes_are_gone(
    integration_client: TestClient,
    integration_settings: Any,
    method: str,
    path: str,
    body: dict[str, str] | None,
) -> None:
    super_admin = create_authenticated_user(
        integration_client, integration_settings, role=UserRole.SUPER_ADMIN
    )
    target = create_authenticated_user(integration_client, integration_settings)

    response = integration_client.request(
        method,
        path.format(user_id=target.id),
        headers=auth_headers(super_admin.access_token),
        json=body,
    )

    assert_error_response(response, status=404, error_code="ROUTE_NOT_FOUND")
    assert (
        integration_client.get("/v1/users/me", headers=auth_headers(target.access_token)).json()[
            "status"
        ]
        == UserStatus.ACTIVE.value
    )


def test_removed_template_profile_creation_is_not_served(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)

    response = integration_client.post(
        "/v1/users/me/profile",
        headers=auth_headers(user.access_token),
        json={"full_name": "John Smith"},
    )

    assert response.status_code == 405
