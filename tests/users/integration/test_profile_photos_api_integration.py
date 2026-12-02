"""`users_set_avatar`, `users_remove_avatar`, `users_set_cover`, `users_remove_cover` through the
real app, database, auth and the real media attachment service (BRQ-02 S9)."""

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.modules.media.infrastructure.persistence.sqlalchemy_models import (
    MediaAttachmentModel,
    MediaObjectModel,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import AuthenticatedUser
from tests.media.integration.test_media_schema_integration import _media

pytestmark = pytest.mark.integration

READY_AT = datetime(2026, 11, 29, 8, 1, tzinfo=UTC)


def _ready(owner: UUID, purpose: str = "avatar", **overrides: object) -> MediaObjectModel:
    fields: dict[str, object] = {
        "owner_user_id": owner,
        "purpose": purpose,
        "status": "ready",
        "object_key": f"public/{purpose}/{uuid4().hex}.jpg",
        "stored_content_type": "image/jpeg",
        "width": 400,
        "height": 300,
        "ready_at": READY_AT,
    }
    fields.update(overrides)
    return _media(**fields)


def _engine(maker: async_sessionmaker[AsyncSession]) -> Any:
    return create_async_engine(maker.kw["bind"].url, poolclass=NullPool)


def _seed(maker: async_sessionmaker[AsyncSession], *rows: MediaObjectModel) -> list[UUID]:
    ids = [row.id for row in rows]

    async def scenario() -> None:
        engine = _engine(maker)
        try:
            async with AsyncSession(engine, expire_on_commit=False) as session:
                session.add_all(rows)
                await session.commit()
        finally:
            await engine.dispose()

    asyncio.run(scenario())
    return ids


def _state(
    maker: async_sessionmaker[AsyncSession], user_id: UUID, *media_ids: UUID
) -> dict[str, Any]:
    async def scenario() -> dict[str, Any]:
        engine = _engine(maker)
        try:
            async with AsyncSession(engine) as session:
                user = (
                    await session.execute(
                        select(UserModel.avatar_media_id, UserModel.cover_media_id).where(
                            UserModel.id == user_id
                        )
                    )
                ).one()
                attachments = (
                    (
                        await session.execute(
                            select(MediaAttachmentModel).where(
                                MediaAttachmentModel.media_id.in_(media_ids)
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                return {
                    "avatar": user.avatar_media_id,
                    "cover": user.cover_media_id,
                    "active": {a.media_id for a in attachments if a.released_at is None},
                    "released": {a.media_id for a in attachments if a.released_at is not None},
                }
        finally:
            await engine.dispose()

    return asyncio.run(scenario())


def _put(client: TestClient, user: AuthenticatedUser, slot: str, media_id: UUID) -> Any:
    return client.put(
        f"/v1/users/me/{slot}", json={"media_id": str(media_id)}, headers=headers_for(user)
    )


def test_a_guest_gets_401(integration_client: TestClient) -> None:
    response = integration_client.put("/v1/users/me/avatar", json={"media_id": str(uuid4())})
    assert_error_response(response, status=401, error_code="INVALID_TOKEN")
    assert_error_response(
        integration_client.delete("/v1/users/me/cover"), status=401, error_code="INVALID_TOKEN"
    )


def test_setting_the_avatar_shows_it_in_the_own_profile_and_the_person_ref(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    user = new_user(integration_client, integration_settings)
    (media_id,) = _seed(integration_session_maker, _ready(user.id))

    response = _put(integration_client, user, "avatar", media_id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "UserOwnProfileResponse")
    assert body["avatar"]["media_id"] == str(media_id)
    assert body["avatar"]["url"].endswith(".jpg") and body["cover"] is None
    profile = integration_client.get("/v1/users/me/profile", headers=headers_for(user)).json()
    assert profile["avatar"]["media_id"] == str(media_id)
    account = integration_client.get("/v1/users/me", headers=headers_for(user)).json()
    assert account["avatar"]["media_id"] == str(media_id)
    state = _state(integration_session_maker, user.id, media_id)
    assert state["avatar"] == media_id and state["active"] == {media_id}


def test_replacing_releases_the_previous_and_undo_restores_it(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    user = new_user(integration_client, integration_settings)
    first, second = _seed(integration_session_maker, _ready(user.id), _ready(user.id))
    _put(integration_client, user, "avatar", first)

    replaced = _put(integration_client, user, "avatar", second)

    assert replaced.json()["avatar"]["media_id"] == str(second)
    state = _state(integration_session_maker, user.id, first, second)
    assert (state["avatar"], state["active"], state["released"]) == (second, {second}, {first})

    removed = integration_client.delete("/v1/users/me/avatar", headers=headers_for(user))
    assert removed.status_code == 200 and removed.json()["avatar"] is None
    state = _state(integration_session_maker, user.id, first, second)
    assert state["avatar"] is None and state["active"] == set()

    undone = _put(integration_client, user, "avatar", second)  # "Undo": the previous media id
    assert undone.json()["avatar"]["media_id"] == str(second)
    state = _state(integration_session_maker, user.id, first, second)
    assert state["avatar"] == second and state["active"] == {second}


def test_the_cover_is_independent_of_the_avatar(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    user = new_user(integration_client, integration_settings)
    avatar, cover = _seed(integration_session_maker, _ready(user.id), _ready(user.id, "cover"))
    _put(integration_client, user, "avatar", avatar)

    response = _put(integration_client, user, "cover", cover)

    body = response.json()
    assert (body["avatar"]["media_id"], body["cover"]["media_id"]) == (str(avatar), str(cover))
    removed = integration_client.delete("/v1/users/me/cover", headers=headers_for(user)).json()
    assert removed["cover"] is None and removed["avatar"]["media_id"] == str(avatar)


@pytest.mark.parametrize(
    ("make", "status", "code"),
    [
        (lambda owner: _ready(owner, "cover"), 422, "MEDIA_PURPOSE_MISMATCH"),
        (lambda owner: _media(owner_user_id=owner), 409, "MEDIA_NOT_READY"),
        (lambda owner: _ready(owner, visibility="hidden"), 409, "MEDIA_NOT_READY"),
        (lambda owner: _ready(uuid4()), 404, "MEDIA_NOT_FOUND"),
    ],
)
def test_a_refused_media_keeps_the_previous_avatar(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
    make: Any,
    status: int,
    code: str,
) -> None:
    user = new_user(integration_client, integration_settings)
    current, refused = _seed(integration_session_maker, _ready(user.id), make(user.id))
    _put(integration_client, user, "avatar", current)

    response = _put(integration_client, user, "avatar", refused)

    assert_error_response(response, status=status, error_code=code)
    state = _state(integration_session_maker, user.id, current, refused)
    assert (state["avatar"], state["active"], state["released"]) == (current, {current}, set())


def test_an_unknown_media_id_is_404_and_a_bad_body_is_422(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = new_user(integration_client, integration_settings)

    assert_error_response(
        _put(integration_client, user, "cover", uuid4()), status=404, error_code="MEDIA_NOT_FOUND"
    )
    bad = integration_client.put(
        "/v1/users/me/avatar", json={"media_id": "not-a-uuid"}, headers=headers_for(user)
    )
    assert_error_response(bad, status=422, error_code="VALIDATION_FAILED")


def test_removing_when_nothing_is_set_is_a_no_op(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = new_user(integration_client, integration_settings)

    response = integration_client.delete("/v1/users/me/avatar", headers=headers_for(user))

    assert response.status_code == 200 and response.json()["avatar"] is None
