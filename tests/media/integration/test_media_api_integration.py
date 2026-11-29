"""`GET /v1/media/{media_id}` through the real app, database and auth (media.yaml)."""

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.media.infrastructure.persistence.sqlalchemy_models import MediaObjectModel
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.geo.integration.geo_support import headers_for, new_user
from tests.media.integration.test_media_schema_integration import _media

pytestmark = pytest.mark.integration


def _seed(maker: async_sessionmaker[AsyncSession], *rows: MediaObjectModel) -> None:
    async def scenario() -> None:
        async with maker() as session:
            session.add_all(rows)
            await session.commit()

    asyncio.run(scenario())


def _ready(owner: UUID, **overrides: object) -> MediaObjectModel:
    fields: dict[str, object] = {
        "owner_user_id": owner,
        "status": "ready",
        "object_key": "public/avatar/token.jpg",
        "stored_content_type": "image/jpeg",
        "width": 640,
        "height": 480,
        "alt_text": "Hello",
        "ready_at": datetime(2026, 11, 29, 8, 1, tzinfo=UTC),
    }
    fields.update(overrides)
    return _media(**fields)


def test_a_guest_gets_401(integration_client: TestClient) -> None:
    assert_error_response(
        integration_client.get(f"/v1/media/{uuid4()}"), status=401, error_code="INVALID_TOKEN"
    )


def test_the_owner_reads_a_ready_image(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    user = new_user(integration_client, integration_settings)
    media = _ready(user.id)
    _seed(integration_session_maker, media)

    response = integration_client.get(f"/v1/media/{media.id}", headers=headers_for(user))

    assert response.status_code == 200
    body = response.json()
    assert_matches_contract_schema(body, "MediaObjectResponse")
    assert body["status"] == "ready" and body["visibility"] == "visible"
    assert body["image"]["media_id"] == str(media.id)
    assert body["image"]["url"].endswith("/public/avatar/token.jpg")
    assert (body["image"]["width"], body["image"]["height"]) == (640, 480)


def test_an_upload_in_progress_has_no_image(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    user = new_user(integration_client, integration_settings)
    media = _media(owner_user_id=user.id)
    _seed(integration_session_maker, media)

    body = integration_client.get(f"/v1/media/{media.id}", headers=headers_for(user)).json()

    assert (body["status"], body["image"], body["rejection_reason"]) == ("uploading", None, None)


def test_the_owner_sees_the_hidden_state_but_no_image(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    user = new_user(integration_client, integration_settings)
    media = _ready(user.id, visibility="hidden")
    _seed(integration_session_maker, media)

    body = integration_client.get(f"/v1/media/{media.id}", headers=headers_for(user)).json()

    assert (body["visibility"], body["image"]) == ("hidden", None)


def test_another_users_object_and_a_purged_file_are_not_found(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    owner = new_user(integration_client, integration_settings)
    stranger = new_user(integration_client, integration_settings)
    mine = _ready(owner.id)
    purged = _ready(owner.id, file_deleted_at=datetime(2026, 11, 29, 9, 0, tzinfo=UTC))
    _seed(integration_session_maker, mine, purged)

    for media_id, user in ((mine.id, stranger), (purged.id, owner), (uuid4(), owner)):
        assert_error_response(
            integration_client.get(f"/v1/media/{media_id}", headers=headers_for(user)),
            status=404,
            error_code="MEDIA_NOT_FOUND",
        )


def test_an_invalid_id_is_a_validation_error(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = new_user(integration_client, integration_settings)

    response = integration_client.get("/v1/media/not-a-uuid", headers=headers_for(user))

    assert response.status_code == 422
