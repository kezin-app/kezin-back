from datetime import UTC, datetime, timedelta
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
        integration_client.get("/v1/users"),
        integration_client.get("/v1/users/me"),
        integration_client.get(f"/v1/users/{user_id}"),
        integration_client.get("/v1/users/me/profile"),
        integration_client.patch("/v1/users/me/profile", json={"display_name": "Aigerim"}),
        integration_client.put("/v1/users/me/commercial", json={"is_commercial": True}),
    ]

    for response in responses:
        assert_error_response(response, status=401, error_code="INVALID_TOKEN")


def test_users_me_profile_rejects_invalid_phone_number_format(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)

    create_response = integration_client.post(
        "/v1/users/me/profile",
        headers=auth_headers(user.access_token),
        json={
            "full_name": "John Smith",
            "phone_number": {"country_code": "KZ", "dial_code": "+7", "number": "7 700 123 45 67"},
        },
    )
    create_body = assert_error_response(create_response, status=422, error_code="VALIDATION_FAILED")
    assert create_body["details"]["field_errors"][0]["field_name"] == "phone_number.number"

    valid_profile_response = integration_client.post(
        "/v1/users/me/profile",
        headers=auth_headers(user.access_token),
        json={
            "full_name": "John Smith",
            "phone_number": {"country_code": "KZ", "dial_code": "+7", "number": "7001234567"},
        },
    )
    assert valid_profile_response.status_code == 201


def test_profile_and_avatar_flow(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)

    profile_response = integration_client.post(
        "/v1/users/me/profile",
        headers=auth_headers(user.access_token),
        json={
            "full_name": "John Smith",
            "phone_number": {"country_code": "KZ", "dial_code": "+7", "number": "7001234567"},
        },
    )
    assert profile_response.status_code == 201
    profile_body = profile_response.json()
    assert profile_body["full_name"] == "John Smith"
    assert profile_body["phone_number"]["country_code"] == "KZ"
    assert profile_body["phone_number"]["dial_code"] == "+7"
    assert profile_body["phone_number"]["number"] == "7001234567"
    assert profile_body["completed_at"] is not None

    duplicate_profile_response = integration_client.post(
        "/v1/users/me/profile",
        headers=auth_headers(user.access_token),
        json={"full_name": "John Smith"},
    )
    assert_error_response(
        duplicate_profile_response, status=409, error_code="USER_PROFILE_ALREADY_EXISTS"
    )

    avatar_response = integration_client.put(
        "/v1/users/me/avatar",
        headers=auth_headers(user.access_token),
        files={"avatar": ("avatar.png", b"avatar-content", "image/png")},
    )
    assert avatar_response.status_code == 200
    assert avatar_response.json()["avatar_url"] is not None

    remove_avatar_response = integration_client.delete(
        "/v1/users/me/avatar",
        headers=auth_headers(user.access_token),
    )
    assert remove_avatar_response.status_code == 200
    assert remove_avatar_response.json()["avatar_url"] is None


def test_users_list_enforces_permissions_and_pagination_validation(
    integration_client: TestClient,
    integration_settings: Any,
) -> None:
    regular_user = create_authenticated_user(integration_client, integration_settings)

    forbidden_response = integration_client.get(
        "/v1/users",
        headers=auth_headers(regular_user.access_token),
    )
    assert_error_response(forbidden_response, status=403, error_code="FORBIDDEN")

    super_admin = create_authenticated_user(
        integration_client,
        integration_settings,
        role=UserRole.SUPER_ADMIN,
    )
    create_authenticated_user(
        integration_client,
        integration_settings,
        role=UserRole.USER,
        email="z-user-sort@example.com",
    )
    create_authenticated_user(
        integration_client,
        integration_settings,
        role=UserRole.USER,
        email="a-user-sort@example.com",
    )

    invalid_query_params: list[dict[str, str | int]] = [
        {"page_number": 0},
        {"limit": 0},
        {"limit": 101},
        {"sorting_method": "oldest"},
        {"sort_key": ""},
    ]
    for params in invalid_query_params:
        validation_response = integration_client.get(
            "/v1/users",
            params=params,
            headers=auth_headers(super_admin.access_token),
        )
        assert_error_response(validation_response, status=422, error_code="VALIDATION_FAILED")

    success_response = integration_client.get(
        "/v1/users",
        params={"page_number": 1, "limit": 10},
        headers=auth_headers(super_admin.access_token),
    )
    assert success_response.status_code == 200
    body = success_response.json()
    assert body["pagination"]["total_items"] >= 4
    assert body["pagination"]["page"] == 1
    assert body["pagination"]["limit"] == 10
    assert len(body["items"]) >= 4

    sorted_response = integration_client.get(
        "/v1/users",
        params={"page_number": 1, "limit": 2, "sorting_method": "asc", "sort_key": "email"},
        headers=auth_headers(super_admin.access_token),
    )
    assert sorted_response.status_code == 200
    sorted_emails = [item["email"] for item in sorted_response.json()["items"]]
    assert sorted_emails == sorted(sorted_emails)

    desc_sorted_response = integration_client.get(
        "/v1/users",
        params={"page_number": 1, "limit": 2, "sorting_method": "desc", "sort_key": "email"},
        headers=auth_headers(super_admin.access_token),
    )
    assert desc_sorted_response.status_code == 200
    desc_sorted_emails = [item["email"] for item in desc_sorted_response.json()["items"]]
    assert desc_sorted_emails == sorted(desc_sorted_emails, reverse=True)

    status_response = integration_client.get(
        "/v1/users",
        params={"status": UserStatus.ACTIVE.value},
        headers=auth_headers(super_admin.access_token),
    )
    assert status_response.status_code == 200
    assert all(
        item["status"] == UserStatus.ACTIVE.value for item in status_response.json()["items"]
    )

    role_response = integration_client.get(
        "/v1/users",
        params={"role": UserRole.USER.value},
        headers=auth_headers(super_admin.access_token),
    )
    assert role_response.status_code == 200
    assert all(item["role"] == UserRole.USER.value for item in role_response.json()["items"])

    verified_response = integration_client.get(
        "/v1/users",
        params={"is_verified": True},
        headers=auth_headers(super_admin.access_token),
    )
    assert verified_response.status_code == 200
    assert all(item["is_verified"] is True for item in verified_response.json()["items"])

    profile_owner = create_authenticated_user(
        integration_client,
        integration_settings,
        role=UserRole.USER,
        email="profile-complete-user@example.com",
    )
    profile_response = integration_client.post(
        "/v1/users/me/profile",
        headers=auth_headers(profile_owner.access_token),
        json={"full_name": "Profile Complete"},
    )
    assert profile_response.status_code == 201

    profile_completed_response = integration_client.get(
        "/v1/users",
        params={"is_profile_completed": True},
        headers=auth_headers(super_admin.access_token),
    )
    assert profile_completed_response.status_code == 200
    assert all(
        item["is_user_data_uploaded"] is True for item in profile_completed_response.json()["items"]
    )
    assert any(
        item["email"] == "profile-complete-user@example.com"
        for item in profile_completed_response.json()["items"]
    )

    future_created_at_response = integration_client.get(
        "/v1/users",
        params={"created_at_from": (datetime.now(UTC) + timedelta(days=1)).isoformat()},
        headers=auth_headers(super_admin.access_token),
    )
    assert future_created_at_response.status_code == 200
    assert future_created_at_response.json()["items"] == []

    search_response = integration_client.get(
        "/v1/users",
        params={"search": "a-user-sort"},
        headers=auth_headers(super_admin.access_token),
    )
    assert search_response.status_code == 200
    assert any(
        item["email"] == "a-user-sort@example.com" for item in search_response.json()["items"]
    )

    invalid_sort_response = integration_client.get(
        "/v1/users",
        params={"sort_key": "not_a_db_column"},
        headers=auth_headers(super_admin.access_token),
    )
    invalid_sort_body = assert_error_response(
        invalid_sort_response, status=422, error_code="INVALID_SORT_KEY"
    )
    assert invalid_sort_body["message"] == "Недопустимое поле сортировки"


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("PATCH", "/v1/users/{user_id}/status", {"status": "banned"}),
        ("PATCH", "/v1/users/{user_id}/role", {"role": "admin"}),
        ("POST", "/v1/users/{user_id}/approve-deletion-request", None),
        ("POST", "/v1/users/me/delete-request", None),
        ("GET", "/v1/users/{user_id}/profile", None),
    ],
)
def test_template_routes_that_wrote_status_or_role_are_gone(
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
