"""`GET`/`PATCH /v1/notifications/settings` through the real app and the migrated tables
(story 20-4; BRQ-10 A2, R1, R2, R9, 4.7, AC1, AC2; BRQ-08 R4)."""

from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationSettingModel,
)
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, create_authenticated_user, run_db_operation

pytestmark = pytest.mark.integration

SETTINGS = "/v1/notifications/settings"
LOCKED = {
    "waitlist_promoted",
    "event_changed",
    "event_cancelled",
    "event_review_status",
    "case_update",
    "decision_applied",
    "account_security",
    "data_export",
}


def _stored(user_id: UUID) -> dict[str, bool]:
    async def query(session: Any) -> dict[str, bool]:
        rows = await session.execute(
            select(NotificationSettingModel).where(NotificationSettingModel.user_id == user_id)
        )
        return {row.type: row.enabled for row in rows.scalars()}

    return run_db_operation(query)


def test_defaults_are_fifteen_rows_all_on(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)

    response = integration_client.get(SETTINGS, headers=auth_headers(user.access_token))

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "NotificationSettingsResponse")
    assert len(body["items"]) == 15
    assert all(item["enabled"] for item in body["items"])
    assert {item["type"] for item in body["items"] if not item["can_disable"]} == LOCKED
    assert body["updated_at"] is None


def test_optional_switches_are_stored_per_user(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)
    other = create_authenticated_user(integration_client, integration_settings)

    response = integration_client.patch(
        SETTINGS,
        json={
            "changes": [
                {"type": "chat_message", "enabled": False},
                {"type": "check_off_reminder", "enabled": False},
                {"type": "account_security", "enabled": True},
            ]
        },
        headers=auth_headers(user.access_token),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "NotificationSettingsResponse")
    switches = {item["type"]: item["enabled"] for item in body["items"]}
    assert switches["chat_message"] is False
    assert switches["check_off_reminder"] is False
    assert switches["account_security"] is True
    assert body["updated_at"] is not None
    assert _stored(user.id) == {"chat_message": False, "check_off_reminder": False}

    again = integration_client.patch(
        SETTINGS,
        json={"changes": [{"type": "chat_message", "enabled": True}]},
        headers=auth_headers(user.access_token),
    )
    assert {item["type"]: item["enabled"] for item in again.json()["items"]}["chat_message"]
    assert _stored(user.id) == {"chat_message": True, "check_off_reminder": False}

    others = integration_client.get(SETTINGS, headers=auth_headers(other.access_token)).json()
    assert all(item["enabled"] for item in others["items"])


def test_turning_a_locked_type_off_is_refused_and_changes_nothing(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)

    response = integration_client.patch(
        SETTINGS,
        json={
            "changes": [
                {"type": "chat_message", "enabled": False},
                {"type": "event_cancelled", "enabled": False},
            ]
        },
        headers=auth_headers(user.access_token),
    )

    assert_error_response(response, status=422, error_code="NOTIFICATION_TYPE_LOCKED")
    assert _stored(user.id) == {}


@pytest.mark.parametrize(
    "body",
    [
        {"changes": []},
        {"changes": [{"type": "marketing_recommendation", "enabled": False}]},
        {"changes": [{"type": "chat_message"}]},
        {},
    ],
)
def test_malformed_changes_are_validation_errors(
    integration_client: TestClient, integration_settings: Any, body: dict[str, Any]
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)

    response = integration_client.patch(
        SETTINGS, json=body, headers=auth_headers(user.access_token)
    )

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


def test_guests_have_no_access(integration_client: TestClient) -> None:
    assert integration_client.get(SETTINGS).status_code == 401
    assert integration_client.patch(SETTINGS, json={"changes": []}).status_code == 401
