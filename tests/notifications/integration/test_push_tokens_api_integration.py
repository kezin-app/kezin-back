"""`PUT`/`DELETE /v1/notifications/push-tokens/current` through the real app and the migrated
tables (story 20-4; BRQ-10 S1 step 3, A1, R5, 4.7, 4.9, AC4, AC5; Decision Q-NOTIFICATIONS-6)."""

import hashlib
import logging
from typing import Any
from uuid import UUID

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.dependencies import get_push_token_cipher
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationPushTokenModel,
)
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    auth_headers,
    create_authenticated_user,
    open_session,
    run_db_operation,
)

pytestmark = pytest.mark.integration

CURRENT = "/v1/notifications/push-tokens/current"


def _token(tag: str) -> str:
    return f"{tag}:APA91b" + "Zx9_-" * 30


def _body(token: str, **overrides: Any) -> dict[str, Any]:
    return {"token": token, "platform": "android", "language": "en", "permission": "granted"} | (
        overrides
    )


def _session_id(settings: Any, access_token: str) -> UUID:
    claims = jwt.decode(access_token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    return UUID(claims["sid"])


def _rows(**filters: Any) -> list[NotificationPushTokenModel]:
    async def query(session: Any) -> list[NotificationPushTokenModel]:
        statement = select(NotificationPushTokenModel).filter_by(**filters)
        return list((await session.execute(statement)).scalars())

    return run_db_operation(query)


def test_the_token_is_stored_encrypted_for_the_session_and_never_returned(
    integration_client: TestClient, integration_settings: Any, caplog: pytest.LogCaptureFixture
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)
    token = _token("first")

    with caplog.at_level(logging.DEBUG):
        response = integration_client.put(
            CURRENT,
            json=_body(token, platform="ios", language="kk", permission="provisional"),
            headers=auth_headers(user.access_token),
        )

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "NotificationPushTokenResponse")
    assert body["platform"] == "ios"
    assert body["language"] == "kk"
    assert body["permission"] == "provisional"
    assert token not in response.text
    assert token not in caplog.text

    [row] = _rows(user_id=user.id)
    assert row.session_id == _session_id(integration_settings, user.access_token)
    assert row.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert token.encode() not in row.token_ciphertext
    assert get_push_token_cipher().decrypt(row.token_ciphertext) == token


def test_a_rotated_token_replaces_the_sessions_row(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)
    headers = auth_headers(user.access_token)
    integration_client.put(CURRENT, json=_body(_token("old")), headers=headers)

    response = integration_client.put(
        CURRENT, json=_body(_token("rotated"), permission="denied"), headers=headers
    )

    assert response.status_code == 200, response.text
    [row] = _rows(user_id=user.id)
    assert row.permission == "denied"
    assert get_push_token_cipher().decrypt(row.token_ciphertext) == _token("rotated")


def test_each_session_keeps_its_own_token(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)
    second = open_session(integration_settings, user.id)

    integration_client.put(
        CURRENT, json=_body(_token("phone")), headers=auth_headers(user.access_token)
    )
    integration_client.put(
        CURRENT, json=_body(_token("tablet")), headers=auth_headers(second.access_token)
    )

    assert {row.session_id for row in _rows(user_id=user.id)} == {
        _session_id(integration_settings, user.access_token),
        _session_id(integration_settings, second.access_token),
    }


def test_a_token_moves_to_the_user_who_registers_it_last(
    integration_client: TestClient, integration_settings: Any
) -> None:
    first = create_authenticated_user(integration_client, integration_settings)
    second = create_authenticated_user(integration_client, integration_settings)
    shared = _token("shared-device")

    integration_client.put(CURRENT, json=_body(shared), headers=auth_headers(first.access_token))
    response = integration_client.put(
        CURRENT, json=_body(shared), headers=auth_headers(second.access_token)
    )

    assert response.status_code == 200, response.text
    assert _rows(user_id=first.id) == []
    [row] = _rows(token_hash=hashlib.sha256(shared.encode()).hexdigest())
    assert row.user_id == second.id


@pytest.mark.parametrize("token", ["has spaces but long enough", "x" * 15])
def test_a_malformed_token_is_refused_without_echoing_it(
    integration_client: TestClient, integration_settings: Any, token: str
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)

    response = integration_client.put(
        CURRENT, json=_body(token), headers=auth_headers(user.access_token)
    )

    code = "PUSH_TOKEN_INVALID" if len(token) >= 16 else "VALIDATION_FAILED"
    assert_error_response(response, status=422, error_code=code)
    assert token not in response.text
    assert _rows(user_id=user.id) == []


def test_web_and_unknown_values_are_validation_errors(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)
    headers = auth_headers(user.access_token)

    for body in (
        _body(_token("a"), platform="web"),
        _body(_token("b"), language="de"),
        _body(_token("c"), permission="unknown"),
        _body(_token("d")) | {"extra": 1},
    ):
        response = integration_client.put(CURRENT, json=body, headers=headers)
        assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


def test_delete_removes_only_the_sessions_token_and_is_idempotent(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(integration_client, integration_settings)
    second = open_session(integration_settings, user.id)
    integration_client.put(
        CURRENT, json=_body(_token("one")), headers=auth_headers(user.access_token)
    )
    integration_client.put(
        CURRENT, json=_body(_token("two")), headers=auth_headers(second.access_token)
    )

    for _ in range(2):
        response = integration_client.delete(CURRENT, headers=auth_headers(user.access_token))
        assert response.status_code == 200, response.text
        assert_matches_contract_schema(response.json(), "SuccessResponse")

    [row] = _rows(user_id=user.id)
    assert row.session_id == _session_id(integration_settings, second.access_token)


def test_guests_have_no_access(integration_client: TestClient) -> None:
    assert integration_client.put(CURRENT, json=_body(_token("g"))).status_code == 401
    assert integration_client.delete(CURRENT).status_code == 401
