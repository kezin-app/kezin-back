"""`POST /v1/media/uploads` through the real app, database, auth and the local S3 store."""

import asyncio
import os
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.common.exceptions.base import DependencyUnavailableError
from app.core.storage import get_object_storage
from app.modules.media.infrastructure.persistence.sqlalchemy_models import MediaObjectModel
from tests.error_contract import assert_error_response
from tests.geo.integration.geo_support import headers_for, new_user

pytestmark = pytest.mark.integration

needs_s3 = pytest.mark.skipif(
    not os.environ.get("TEST_S3_ENDPOINT_URL"),
    reason="No S3 endpoint configured: set TEST_S3_ENDPOINT_URL (CI has no S3 service)",
)

UPLOADS = "/v1/media/uploads"
MB = 1024 * 1024


def _count(maker: async_sessionmaker[AsyncSession]) -> int:
    """Rows in `media_objects`, read on a fresh engine so each call owns its event loop."""

    async def scenario() -> int:
        engine = create_async_engine(maker.kw["bind"].url, poolclass=NullPool)
        try:
            async with engine.connect() as connection:
                result = await connection.execute(
                    select(func.count()).select_from(MediaObjectModel)
                )
                return int(result.scalar_one())
        finally:
            await engine.dispose()

    return asyncio.run(scenario())


def _reserve(client: TestClient, user: Any, **overrides: object) -> Any:
    body = {"purpose": "avatar", "content_type": "image/jpeg", "size_bytes": 1000, **overrides}
    return client.post(UPLOADS, json=body, headers=headers_for(user))


def test_a_guest_gets_401(integration_client: TestClient) -> None:
    response = integration_client.post(
        UPLOADS, json={"purpose": "avatar", "content_type": "image/jpeg", "size_bytes": 1}
    )
    assert_error_response(response, status=401, error_code="INVALID_TOKEN")


@needs_s3
def test_a_reservation_returns_a_presigned_put_bound_to_type_and_length(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = new_user(integration_client, integration_settings)

    response = _reserve(integration_client, user, size_bytes=5)

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {
        "media_id",
        "upload_url",
        "upload_method",
        "upload_headers",
        "upload_expires_at",
    }
    assert body["upload_method"] == "PUT"
    assert body["upload_headers"] == {"Content-Type": "image/jpeg", "Content-Length": "5"}
    assert f"staging/{body['media_id']}" in body["upload_url"]
    headers = body["upload_headers"]
    assert httpx.put(body["upload_url"], content=b"12345", headers=headers).status_code == 200


@needs_s3
def test_the_store_refuses_another_length_and_another_type(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = new_user(integration_client, integration_settings)
    body = _reserve(integration_client, user, size_bytes=5).json()
    url = body["upload_url"]

    too_long = httpx.put(url, content=b"1234567890", headers={"Content-Type": "image/jpeg"})
    wrong_type = httpx.put(url, content=b"12345", headers={"Content-Type": "image/png"})

    assert too_long.status_code == 403
    assert wrong_type.status_code == 403


@pytest.mark.parametrize(
    ("overrides", "status", "code"),
    [
        ({"size_bytes": 12 * MB}, 422, "MEDIA_TOO_LARGE"),
        ({"purpose": "report_evidence", "size_bytes": 6 * MB}, 422, "MEDIA_TOO_LARGE"),
        ({"content_type": "image/gif"}, 422, "MEDIA_UNSUPPORTED_FORMAT"),
        ({"purpose": "place_photo"}, 403, "MEDIA_PURPOSE_NOT_ALLOWED"),
        ({"size_bytes": 0}, 422, "VALIDATION_FAILED"),
        ({"purpose": "banner"}, 422, "VALIDATION_FAILED"),
    ],
)
def test_a_refused_reservation_creates_no_row(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
    overrides: dict[str, object],
    status: int,
    code: str,
) -> None:
    user = new_user(integration_client, integration_settings)
    before = _count(integration_session_maker)

    response = _reserve(integration_client, user, **overrides)

    assert_error_response(response, status=status, error_code=code)
    assert _count(integration_session_maker) == before


def test_a_signing_failure_is_503_and_creates_no_row(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    class DownStorage:
        async def presign_put(self, *args: object, **kwargs: object) -> None:
            raise DependencyUnavailableError("s3")

    user = new_user(integration_client, integration_settings)
    before = _count(integration_session_maker)
    app = integration_client.app
    app.dependency_overrides[get_object_storage] = lambda: DownStorage()  # type: ignore[attr-defined]
    try:
        response = _reserve(integration_client, user)
    finally:
        app.dependency_overrides.pop(get_object_storage, None)  # type: ignore[attr-defined]

    assert_error_response(response, status=503, error_code="DEPENDENCY_UNAVAILABLE")
    assert _count(integration_session_maker) == before
