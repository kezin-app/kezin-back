"""`admin_media_create_upload` and `admin_media_complete_upload` through the real app and the
migrated tables (story 8-11): a moderator reserves and completes a place photo, both steps are
audited, the photo attaches to a new place, and the refusals leave nothing behind. The object
store is an in-memory stand-in (CI has no S3 service)."""

import io
from collections.abc import Generator
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.storage import PresignedUpload, get_object_storage
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from app.modules.media.infrastructure.persistence.sqlalchemy_models import MediaObjectModel
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, run_db_operation
from tests.places.integration.test_admin_places_write_api_integration import _body
from tests.sms_sign_in import discard_sms, restore_sms

pytestmark = pytest.mark.integration

UPLOADS = "/v1/admin/media/uploads"
MB = 1024 * 1024


class FakeObjectStorage:
    """The object-store calls media makes, in memory."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    async def presign_put(
        self,
        key: str,
        content_type: str,
        *,
        expires_in_seconds: int | None = None,
        content_length: int | None = None,
    ) -> PresignedUpload:
        return PresignedUpload(
            url=f"https://store.example.test/{key}",
            headers=MappingProxyType(
                {"Content-Type": content_type, "Content-Length": str(content_length)}
            ),
            expires_at=datetime(2026, 12, 5, tzinfo=UTC),
        )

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
        return f"https://signed.example.test/{key}", datetime(2026, 12, 5, tzinfo=UTC)


@pytest.fixture()
def storage(integration_client: TestClient) -> Generator[FakeObjectStorage]:
    fake = FakeObjectStorage()
    app = integration_client.app
    app.dependency_overrides[get_object_storage] = lambda: fake  # type: ignore[attr-defined]
    discard_sms(app)
    yield fake
    restore_sms(app)
    app.dependency_overrides.pop(get_object_storage, None)  # type: ignore[attr-defined]


def _staff(client: TestClient, role: str) -> tuple[Staff, dict[str, str]]:
    staff = Staff(role)
    response = staff.sign_in(client)
    assert response.status_code == 200
    return staff, auth_headers(response.json()["access_token"])


def _jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 48), (10, 120, 200)).save(out, "JPEG")
    return out.getvalue()


def _reserve(client: TestClient, headers: dict[str, str], **overrides: object) -> Any:
    body = {"purpose": "place_photo", "content_type": "image/jpeg", "size_bytes": 1000}
    return client.post(UPLOADS, headers=headers, json={**body, **overrides})


def _complete(client: TestClient, headers: dict[str, str], media_id: str) -> Any:
    return client.post(f"/v1/admin/media/{media_id}/complete", headers=headers)


def _row(media_id: UUID) -> MediaObjectModel:
    async def read(session: AsyncSession) -> MediaObjectModel:
        return (
            await session.execute(select(MediaObjectModel).where(MediaObjectModel.id == media_id))
        ).scalar_one()

    return run_db_operation(read)


def _media_count() -> int:
    async def read(session: AsyncSession) -> int:
        return int(await session.scalar(select(func.count()).select_from(MediaObjectModel)) or 0)

    return run_db_operation(read)


def _audits(object_id: UUID) -> list[tuple[str, dict[str, Any]]]:
    async def read(session: AsyncSession) -> list[tuple[str, dict[str, Any]]]:
        rows = await session.execute(
            select(AuditActionEntryModel)
            .where(AuditActionEntryModel.object_id == object_id)
            .order_by(AuditActionEntryModel.seq)
        )
        return [(entry.action, dict(entry.details)) for entry in rows.scalars()]

    return run_db_operation(read)


def test_a_moderator_uploads_a_place_photo_and_attaches_it_to_a_place(
    integration_client: TestClient, storage: FakeObjectStorage
) -> None:
    staff, headers = _staff(integration_client, "moderator")

    reserved = _reserve(integration_client, headers)

    assert reserved.status_code == 201, reserved.text
    body = reserved.json()
    # The contract-body helper cannot read the free-form `upload_headers` map; check the shape here.
    assert set(body) == {
        "media_id",
        "upload_url",
        "upload_method",
        "upload_headers",
        "upload_expires_at",
    }
    assert body["upload_method"] == "PUT"
    assert body["upload_headers"] == {"Content-Type": "image/jpeg", "Content-Length": "1000"}
    media_id = UUID(body["media_id"])
    row = _row(media_id)
    assert (row.owner_user_id, row.purpose, row.status) == (
        staff.user_id,
        "place_photo",
        "uploading",
    )

    storage.objects[row.staging_key] = (_jpeg(), "image/jpeg")
    completed = _complete(integration_client, headers, str(media_id))

    assert completed.status_code == 200, completed.text
    assert_matches_contract_schema(completed.json(), "AdminMediaObjectResponse")
    assert completed.json()["status"] == "ready"
    assert completed.json()["image"] is not None
    assert _row(media_id).object_key.startswith("public/place_photo/")

    again = _complete(integration_client, headers, str(media_id))
    assert again.status_code == 200
    assert again.json() == completed.json()
    assert _audits(media_id) == [
        ("media.place_photo.reserved", {"size_bytes": 1000, "content_type": "image/jpeg"}),
        ("media.place_photo.completed", {"size_bytes": 1000, "content_type": "image/jpeg"}),
    ]

    alt = {"ru": "Вход", "kk": None, "en": None}
    place = integration_client.post(
        "/v1/admin/places",
        headers=headers,
        json=_body(photos=[{"media_id": str(media_id), "alt_text": alt}]),
    )
    assert place.status_code == 201, place.text
    assert len(place.json()["photos"]) == 1


def test_a_rejected_place_photo_is_audited_and_answered_422(
    integration_client: TestClient, storage: FakeObjectStorage
) -> None:
    _, headers = _staff(integration_client, "admin")
    media_id = UUID(_reserve(integration_client, headers).json()["media_id"])
    storage.objects[_row(media_id).staging_key] = (b"not an image at all", "image/jpeg")

    response = _complete(integration_client, headers, str(media_id))

    assert_error_response(response, status=422, error_code="MEDIA_UNSUPPORTED_FORMAT")
    assert _row(media_id).status == "rejected"
    assert [action for action, _ in _audits(media_id)] == [
        "media.place_photo.reserved",
        "media.place_photo.completed",
    ]


def test_only_the_uploader_completes_and_a_missing_file_is_409(
    integration_client: TestClient, storage: FakeObjectStorage
) -> None:
    _, headers = _staff(integration_client, "moderator")
    _, other = _staff(integration_client, "super_admin")
    media_id = _reserve(integration_client, headers).json()["media_id"]

    assert_error_response(
        _complete(integration_client, other, media_id), status=404, error_code="MEDIA_NOT_FOUND"
    )
    assert_error_response(
        _complete(integration_client, headers, media_id),
        status=409,
        error_code="MEDIA_UPLOAD_MISSING",
    )
    assert_error_response(
        _complete(integration_client, headers, str(uuid4())),
        status=404,
        error_code="MEDIA_NOT_FOUND",
    )


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"size_bytes": 11 * MB}, "MEDIA_TOO_LARGE"),
        ({"content_type": "image/gif"}, "MEDIA_UNSUPPORTED_FORMAT"),
        ({"purpose": "avatar"}, "VALIDATION_FAILED"),
    ],
)
def test_a_refused_reservation_leaves_no_row(
    integration_client: TestClient,
    storage: FakeObjectStorage,
    overrides: dict[str, object],
    code: str,
) -> None:
    _, headers = _staff(integration_client, "moderator")
    before = _media_count()

    response = _reserve(integration_client, headers, **overrides)

    assert_error_response(response, status=422, error_code=code)
    assert _media_count() == before


def test_support_and_app_users_cannot_upload_place_photos(
    integration_client: TestClient, storage: FakeObjectStorage
) -> None:
    _, headers = _staff(integration_client, "support")
    before = _media_count()

    assert_error_response(_reserve(integration_client, headers), status=403, error_code="FORBIDDEN")
    assert_error_response(
        _complete(integration_client, headers, str(uuid4())), status=403, error_code="FORBIDDEN"
    )
    assert_error_response(
        integration_client.post(
            UPLOADS, json={"purpose": "place_photo", "content_type": "image/jpeg", "size_bytes": 1}
        ),
        status=401,
        error_code="INVALID_TOKEN",
    )
    assert _media_count() == before
