"""`POST /v1/media/{media_id}/complete` through the real app and database. The object store is an
in-memory stand-in (CI has no S3 service); the real store is exercised by the last test, which
skips without `TEST_S3_ENDPOINT_URL`."""

import asyncio
import io
import os
from datetime import UTC, datetime
from typing import Any, NamedTuple
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.outbox.models import OutboxEventModel
from app.core.storage import get_object_storage
from app.modules.media.infrastructure.persistence.sqlalchemy_models import MediaObjectModel
from tests.error_contract import assert_error_response
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import AuthenticatedUser
from tests.media.integration.test_media_schema_integration import _media

pytestmark = pytest.mark.integration

GPS_IFD = 0x8825
MB = 1024 * 1024


class FakeObjectStorage:
    """The object-store calls media makes, in memory."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    async def head_object_size(self, key: str) -> int | None:
        return len(self.objects[key][0]) if key in self.objects else None

    async def get_object_bytes(self, key: str, *, max_bytes: int) -> bytes:
        return self.objects[key][0][:max_bytes]

    async def put_object(self, key: str, body: bytes, content_type: str) -> None:
        self.objects[key] = (body, content_type)

    async def delete_object(self, key: str) -> None:
        self.objects.pop(key, None)

    async def presign_get(
        self, key: str, *, expires_in_seconds: int, inline: bool = False
    ) -> tuple[str, datetime]:
        return f"https://signed.example.test/{key}", datetime(2026, 11, 29, tzinfo=UTC)


def _jpeg_with_gps() -> bytes:
    exif = Image.Exif()
    exif[0x010F] = "SyntheticMaker"
    exif[GPS_IFD] = {1: "N", 2: (43.0, 14.0, 17.0), 3: "E", 4: (76.0, 56.0, 43.0)}
    out = io.BytesIO()
    Image.new("RGB", (64, 48), (10, 120, 200)).save(out, "JPEG", exif=exif)
    return out.getvalue()


def _use_storage(client: TestClient, storage: FakeObjectStorage) -> None:
    client.app.dependency_overrides[get_object_storage] = lambda: storage  # type: ignore[attr-defined]


def _fresh_engine(maker: async_sessionmaker[AsyncSession]) -> Any:
    return create_async_engine(maker.kw["bind"].url, poolclass=NullPool)


class Seeded(NamedTuple):
    id: UUID
    staging_key: str


def _seed(
    maker: async_sessionmaker[AsyncSession], user: AuthenticatedUser, **overrides: object
) -> Seeded:
    media_id = uuid4()
    media = _media(
        id=media_id, owner_user_id=user.id, staging_key=f"staging/{media_id}", **overrides
    )

    async def scenario() -> None:
        engine = _fresh_engine(maker)
        try:
            async with AsyncSession(engine) as session:
                session.add(media)
                await session.commit()
        finally:
            await engine.dispose()

    asyncio.run(scenario())
    return Seeded(media_id, f"staging/{media_id}")


def _load(maker: async_sessionmaker[AsyncSession], media_id: UUID) -> tuple[Any, list[Any]]:
    async def scenario() -> tuple[Any, list[Any]]:
        engine = _fresh_engine(maker)
        try:
            async with AsyncSession(engine) as session:
                row = (
                    await session.execute(
                        select(MediaObjectModel).where(MediaObjectModel.id == media_id)
                    )
                ).scalar_one()
                events = (
                    (
                        await session.execute(
                            select(OutboxEventModel).where(
                                OutboxEventModel.name == "media.media.rejected",
                                OutboxEventModel.aggregate_id == media_id,
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                return row, list(events)
        finally:
            await engine.dispose()

    return asyncio.run(scenario())


def _complete(client: TestClient, user: AuthenticatedUser, media_id: UUID) -> Any:
    return client.post(f"/v1/media/{media_id}/complete", headers=headers_for(user))


def test_a_guest_gets_401(integration_client: TestClient) -> None:
    assert_error_response(
        integration_client.post(f"/v1/media/{uuid4()}/complete"),
        status=401,
        error_code="INVALID_TOKEN",
    )


def test_a_valid_upload_is_processed_without_gps_and_marked_ready(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    storage = FakeObjectStorage()
    _use_storage(integration_client, storage)
    user = new_user(integration_client, integration_settings)
    media = _seed(integration_session_maker, user)
    source = _jpeg_with_gps()
    storage.objects[media.staging_key] = (source, "image/jpeg")

    response = _complete(integration_client, user, media.id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["status"], body["visibility"], body["rejection_reason"]) == (
        "ready",
        "visible",
        None,
    )
    assert (body["image"]["width"], body["image"]["height"]) == (64, 48)
    row, _ = _load(integration_session_maker, media.id)
    assert row.status == "ready" and row.stored_content_type == "image/jpeg"
    assert row.object_key.startswith("public/avatar/") and row.ready_at is not None
    assert len(row.sha256) == 64 and row.size_bytes == len(storage.objects[row.object_key][0])
    stored = Image.open(io.BytesIO(storage.objects[row.object_key][0]))
    assert not stored.getexif().get_ifd(GPS_IFD) and dict(stored.getexif()) == {}
    assert media.staging_key not in storage.objects
    assert body["image"]["url"].endswith(row.object_key)


def test_a_repeat_returns_the_same_object(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    storage = FakeObjectStorage()
    _use_storage(integration_client, storage)
    user = new_user(integration_client, integration_settings)
    media = _seed(integration_session_maker, user)
    storage.objects[media.staging_key] = (_jpeg_with_gps(), "image/jpeg")

    first = _complete(integration_client, user, media.id)
    second = _complete(integration_client, user, media.id)

    assert second.status_code == 200 and second.json() == first.json()


def test_completing_before_the_put_is_409_and_the_object_stays_uploading(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    _use_storage(integration_client, FakeObjectStorage())
    user = new_user(integration_client, integration_settings)
    media = _seed(integration_session_maker, user)

    assert_error_response(
        _complete(integration_client, user, media.id), status=409, error_code="MEDIA_UPLOAD_MISSING"
    )

    row, _ = _load(integration_session_maker, media.id)
    assert row.status == "uploading"


@pytest.mark.parametrize(
    ("payload", "error_code", "reason"),
    [
        (b"x" * (10 * MB + 1), "MEDIA_TOO_LARGE", "too_large"),
        (b"GIF89a" + b"0" * 100, "MEDIA_UNSUPPORTED_FORMAT", "unsupported_format"),
        (b"\xff\xd8\xff" + b"broken" * 10, "MEDIA_UNREADABLE", "unreadable"),
    ],
)
def test_a_rejected_file_is_committed_before_the_error_and_emits_the_event(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
    payload: bytes,
    error_code: str,
    reason: str,
) -> None:
    storage = FakeObjectStorage()
    _use_storage(integration_client, storage)
    user = new_user(integration_client, integration_settings)
    media = _seed(integration_session_maker, user)
    storage.objects[media.staging_key] = (payload, "image/jpeg")

    response = _complete(integration_client, user, media.id)

    assert_error_response(response, status=422, error_code=error_code)
    row, events = _load(integration_session_maker, media.id)
    assert (row.status, row.rejection_reason, row.object_key) == ("rejected", reason, None)
    (event,) = events
    assert event.payload == {
        "media_id": str(media.id),
        "owner_id": str(user.id),
        "purpose": "avatar",
        "reason_code": reason,
    }
    assert storage.objects == {}
    # A rejected object cannot be completed again.
    assert_error_response(
        _complete(integration_client, user, media.id), status=404, error_code="MEDIA_NOT_FOUND"
    )


def test_another_users_object_is_not_found(
    integration_client: TestClient,
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    _use_storage(integration_client, FakeObjectStorage())
    owner = new_user(integration_client, integration_settings)
    stranger = new_user(integration_client, integration_settings)
    media = _seed(integration_session_maker, owner)

    assert_error_response(
        _complete(integration_client, stranger, media.id), status=404, error_code="MEDIA_NOT_FOUND"
    )


@pytest.mark.skipif(
    not os.environ.get("TEST_S3_ENDPOINT_URL"),
    reason="No S3 endpoint configured: set TEST_S3_ENDPOINT_URL (CI has no S3 service)",
)
def test_the_whole_flow_against_the_real_store_strips_gps(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = new_user(integration_client, integration_settings)
    source = _jpeg_with_gps()
    reservation = integration_client.post(
        "/v1/media/uploads",
        json={"purpose": "cover", "content_type": "image/jpeg", "size_bytes": len(source)},
        headers=headers_for(user),
    ).json()
    put = httpx.put(
        reservation["upload_url"], content=source, headers=reservation["upload_headers"]
    )
    assert put.status_code == 200

    response = _complete(integration_client, user, UUID(reservation["media_id"]))

    assert response.status_code == 200, response.text
    image_url = response.json()["image"]["url"]
    stored = httpx.get(image_url)
    assert stored.status_code == 200
    exif = Image.open(io.BytesIO(stored.content)).getexif()
    assert not exif.get_ifd(GPS_IFD) and dict(exif) == {}
    again = _complete(integration_client, user, UUID(reservation["media_id"]))
    assert again.json() == response.json()
