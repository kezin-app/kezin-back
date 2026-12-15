"""Presigned PUT and GET, object writes and deletes, and readiness against the local stack's S3
store (CAP-14; users story 3-9).

`make test-all` and `make test-integration` pass the stack's endpoint in `TEST_S3_ENDPOINT_URL`;
CI has no S3 service, so these tests skip there. They write to the dedicated test bucket
(`TEST_S3_BUCKET`, `kezin-media-test` by default) and refuse the development `S3_BUCKET`.
"""

import asyncio
import logging
import os
from collections.abc import AsyncIterator, Generator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import botocore.auth
import httpx
import pytest
from aiobotocore.session import get_session
from botocore.compat import get_current_datetime
from fastapi.testclient import TestClient

from app.common.exceptions.base import DependencyUnavailableError
from app.common.responses.error_response import ErrorResponse
from app.core.config import Settings, get_settings
from app.core.storage import WorkerObjectStorage, open_object_storage, s3_client_config
from tests.reset_guards import development_s3_bucket, s3_bucket_refusal

pytestmark = pytest.mark.integration

PNG_BYTES = b"\x89PNG\r\n\x1a\nsynthetic-image-bytes"


@pytest.fixture(scope="module")
def s3_settings() -> Settings:
    if os.environ.get("RUN_INTEGRATION_TESTS") != "1":
        pytest.skip("Set RUN_INTEGRATION_TESTS=1 to run integration tests")
    if not os.environ.get("TEST_S3_ENDPOINT_URL"):
        pytest.skip(
            "No S3 endpoint configured: set TEST_S3_ENDPOINT_URL (make test-all passes the local "
            "stack's store; CI has no S3 service)"
        )
    settings = get_settings()
    refusal = s3_bucket_refusal(settings.s3_bucket, development_s3_bucket())
    if refusal is not None:
        pytest.fail(refusal)
    return settings


@asynccontextmanager
async def _raw_client(settings: Settings) -> AsyncIterator[Any]:
    async with get_session().create_client(
        "s3",
        endpoint_url=settings.s3_endpoint_url,
        region_name=settings.s3_region,
        aws_access_key_id=settings.aws_access_key_id,
        aws_secret_access_key=settings.aws_secret_access_key,
        config=s3_client_config(),
    ) as client:
        yield client


async def _read_object(settings: Settings, key: str) -> tuple[bytes, str]:
    async with _raw_client(settings) as client:
        response = await client.get_object(Bucket=settings.s3_bucket, Key=key)
        async with response["Body"] as body:
            return await body.read(), response["ContentType"]


async def _object_exists(settings: Settings, key: str) -> bool:
    async with _raw_client(settings) as client:
        listing = await client.list_objects_v2(Bucket=settings.s3_bucket, Prefix=key)
        return any(item["Key"] == key for item in listing.get("Contents", []))


async def _delete_object(settings: Settings, key: str) -> None:
    async with _raw_client(settings) as client:
        await client.delete_object(Bucket=settings.s3_bucket, Key=key)


async def _presign(settings: Settings, key: str, **kwargs: Any) -> Any:
    async with open_object_storage(settings) as storage:
        return await storage.presign_put(key, "image/png", **kwargs)


@pytest.fixture()
def object_key(s3_settings: Settings) -> Generator[str]:
    key = f"tests/storage/{uuid4()}.png"
    yield key
    asyncio.run(_delete_object(s3_settings, key))


def test_presigned_put_stores_the_object_from_the_host(
    s3_settings: Settings,
    object_key: str,
) -> None:
    upload = asyncio.run(_presign(s3_settings, object_key))

    assert upload.url.startswith(f"{s3_settings.s3_public_endpoint_url}/{s3_settings.s3_bucket}/")
    response = httpx.put(upload.url, content=PNG_BYTES, headers=dict(upload.headers))

    assert response.status_code == 200
    assert asyncio.run(_read_object(s3_settings, object_key)) == (PNG_BYTES, "image/png")


def test_presigned_put_with_another_content_type_is_refused(
    s3_settings: Settings,
    object_key: str,
) -> None:
    upload = asyncio.run(_presign(s3_settings, object_key))

    response = httpx.put(upload.url, content=PNG_BYTES, headers={"Content-Type": "image/jpeg"})

    assert response.status_code == 403
    assert not asyncio.run(_object_exists(s3_settings, object_key))


def test_presigned_put_after_expiry_is_refused(
    s3_settings: Settings,
    object_key: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Signed as if 10 minutes ago with a 60 s lifetime: expired by 9 minutes, far beyond any
    # clock drift between the host and the store's VM, and no sleep.
    signed_at = get_current_datetime() - timedelta(minutes=10)
    monkeypatch.setattr(botocore.auth, "get_current_datetime", lambda **_kwargs: signed_at)
    upload = asyncio.run(_presign(s3_settings, object_key, expires_in_seconds=60))
    monkeypatch.undo()

    response = httpx.put(upload.url, content=PNG_BYTES, headers=dict(upload.headers))

    assert response.status_code == 403
    assert not asyncio.run(_object_exists(s3_settings, object_key))


JSON_BYTES = '{"users": {"display_name": "Синтетик"}}'.encode()


@pytest.fixture()
def export_key(s3_settings: Settings) -> Generator[str]:
    key = f"tests/storage/{uuid4()}.json"
    yield key
    asyncio.run(_delete_object(s3_settings, key))


def test_a_stored_object_is_read_back_from_the_host_through_a_presigned_get(
    s3_settings: Settings, export_key: str
) -> None:
    async def scenario() -> tuple[str, Any]:
        async with open_object_storage(s3_settings) as storage:
            await storage.put_object(export_key, JSON_BYTES, "application/json")
            return await storage.presign_get(export_key, expires_in_seconds=300)

    url, expires_at = asyncio.run(scenario())

    assert asyncio.run(_read_object(s3_settings, export_key)) == (JSON_BYTES, "application/json")
    assert url.startswith(f"{s3_settings.s3_public_endpoint_url}/{s3_settings.s3_bucket}/")
    assert timedelta(seconds=290) < expires_at - datetime.now(UTC) <= timedelta(seconds=300)
    response = httpx.get(url)
    assert response.status_code == 200
    assert response.content == JSON_BYTES
    assert response.headers["content-type"] == "application/json; charset=utf-8"
    # The object is private: the same address without the signature is refused.
    assert httpx.get(url.split("?", 1)[0]).status_code == 403


def test_a_presigned_get_is_served_as_a_json_download(
    s3_settings: Settings, export_key: str
) -> None:
    async def scenario() -> str:
        async with open_object_storage(s3_settings) as storage:
            await storage.put_object(export_key, JSON_BYTES, "text/plain")
            return (await storage.presign_get(export_key, expires_in_seconds=300))[0]

    response = httpx.get(asyncio.run(scenario()))

    assert response.status_code == 200
    assert response.headers["content-disposition"] == (
        'attachment; filename="kezin-data-export.json"'
    )
    assert response.headers["content-type"] == "application/json; charset=utf-8"


def test_a_presigned_get_after_expiry_is_refused(
    s3_settings: Settings, export_key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> str:
        async with open_object_storage(s3_settings) as storage:
            await storage.put_object(export_key, JSON_BYTES, "application/json")
            signed_at = get_current_datetime() - timedelta(minutes=10)
            monkeypatch.setattr(botocore.auth, "get_current_datetime", lambda **_kwargs: signed_at)
            url, _ = await storage.presign_get(export_key, expires_in_seconds=60)
            monkeypatch.undo()
            return url

    response = httpx.get(asyncio.run(scenario()))

    assert response.status_code == 403
    assert JSON_BYTES not in response.content


def test_a_deleted_object_is_gone_and_deleting_it_again_is_not_an_error(
    s3_settings: Settings, export_key: str
) -> None:
    async def scenario() -> str:
        async with open_object_storage(s3_settings) as storage:
            await storage.put_object(export_key, JSON_BYTES, "application/json")
            url, _ = await storage.presign_get(export_key, expires_in_seconds=300)
            await storage.delete_object(export_key)
            await storage.delete_object(export_key)
            return url

    url = asyncio.run(scenario())

    assert not asyncio.run(_object_exists(s3_settings, export_key))
    assert httpx.get(url).status_code == 404


def test_writing_to_a_store_that_is_down_is_a_dependency_failure(s3_settings: Settings) -> None:
    broken = s3_settings.model_copy(update={"s3_endpoint_url": "http://127.0.0.1:1"})

    async def scenario() -> None:
        async with WorkerObjectStorage(lambda: broken).open() as storage:
            await storage.put_object(
                "tests/storage/unreachable.json", JSON_BYTES, "application/json"
            )

    with pytest.raises(DependencyUnavailableError) as error:
        asyncio.run(scenario())

    assert error.value.dependency == "s3"


def test_the_worker_storage_writes_and_deletes_with_the_settings_store(
    s3_settings: Settings, export_key: str
) -> None:
    storage = WorkerObjectStorage(lambda: s3_settings)

    async def put() -> None:
        async with storage.open() as client:
            await client.put_object(export_key, JSON_BYTES, "application/json")

    async def delete() -> None:
        async with storage.open() as client:
            await client.delete_object(export_key)

    asyncio.run(put())
    assert asyncio.run(_read_object(s3_settings, export_key))[0] == JSON_BYTES

    asyncio.run(delete())
    assert not asyncio.run(_object_exists(s3_settings, export_key))


@pytest.mark.parametrize(
    "overrides",
    [
        {"s3_bucket": "kezin-missing-bucket"},
        {"s3_endpoint_url": "http://127.0.0.1:1"},
        {"aws_secret_access_key": "synthetic-wrong-secret-access-key"},
    ],
    ids=["bucket_missing", "store_down", "wrong_credentials"],
)
def test_readiness_fails_closed_when_the_store_is_unusable(
    s3_settings: Settings,
    integration_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    overrides: dict[str, str],
) -> None:
    from app import main

    broken_settings = s3_settings.model_copy(update=overrides)
    monkeypatch.setattr(main, "get_settings", lambda: broken_settings)
    # `create_app` reconfigures the root logger, so the records are collected on the logger itself.
    records: list[logging.LogRecord] = []
    collector = logging.Handler()
    collector.emit = records.append  # type: ignore[method-assign]
    health_logger = logging.getLogger("app.core.health")
    health_logger.addHandler(collector)
    try:
        with TestClient(main.create_app(), raise_server_exceptions=False) as client:
            response = client.get("/health/ready")
    finally:
        health_logger.removeHandler(collector)
    logs = "\n".join(record.getMessage() for record in records)

    assert response.status_code == 503
    assert ErrorResponse.model_validate(response.json()).details.error_code == (
        "DEPENDENCY_UNAVAILABLE"
    )
    assert "readiness_check_failed dependency=s3" in logs
    assert all(record.levelno == logging.WARNING for record in records)
    assert s3_settings.aws_secret_access_key not in logs
    assert broken_settings.aws_secret_access_key not in logs
    assert broken_settings.aws_secret_access_key not in response.text
