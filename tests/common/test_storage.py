import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError, NoCredentialsError

from app.common.exceptions.base import DependencyUnavailableError
from app.core.config import Settings
from app.core.storage import (
    ObjectStorage,
    PresignedUpload,
    WorkerObjectStorage,
    open_object_storage,
)

INTERNAL_ENDPOINT = "http://s3:8333"
PUBLIC_ENDPOINT = "http://127.0.0.1:18333"
BUCKET = "synthetic-bucket"
SECRET = "synthetic-secret-access-key"


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "s3_endpoint_url": INTERNAL_ENDPOINT,
        "S3_PUBLIC_ENDPOINT_URL": PUBLIC_ENDPOINT,
        "s3_bucket": BUCKET,
        "aws_secret_access_key": SECRET,
        **overrides,
    }
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


async def _presign(settings: Settings, **kwargs: Any) -> PresignedUpload:
    async with open_object_storage(settings) as storage:
        return await storage.presign_put("events/photo.jpg", "image/jpeg", **kwargs)


def test_presigned_put_uses_the_public_endpoint_path_style_and_binds_the_content_type() -> None:
    before = datetime.now(UTC)

    upload = asyncio.run(_presign(_settings()))

    url = urlparse(upload.url)
    query = parse_qs(url.query)
    assert f"{url.scheme}://{url.netloc}" == PUBLIC_ENDPOINT
    assert url.path == f"/{BUCKET}/events/photo.jpg"
    assert query["X-Amz-Expires"] == ["900"]
    assert "content-type" in query["X-Amz-SignedHeaders"][0].split(";")
    assert not any(name.lower().startswith("x-amz-checksum") for name in query)
    assert "x-amz-sdk-checksum-algorithm" not in {name.lower() for name in query}
    assert SECRET not in upload.url
    assert upload.method == "PUT"
    assert dict(upload.headers) == {"Content-Type": "image/jpeg"}
    assert before + timedelta(seconds=899) <= upload.expires_at
    assert upload.expires_at <= datetime.now(UTC) + timedelta(seconds=900)


def test_presigned_put_lifetime_can_be_shortened() -> None:
    upload = asyncio.run(_presign(_settings(), expires_in_seconds=60))

    assert parse_qs(urlparse(upload.url).query)["X-Amz-Expires"] == ["60"]


def test_presign_uses_the_in_network_endpoint_when_both_are_the_same() -> None:
    settings = _settings(S3_PUBLIC_ENDPOINT_URL=INTERNAL_ENDPOINT)

    upload = asyncio.run(_presign(settings))

    assert upload.url.startswith(f"{INTERNAL_ENDPOINT}/{BUCKET}/")


@pytest.mark.parametrize(
    ("key", "content_type", "expires_in_seconds"),
    [
        ("", "image/jpeg", None),
        ("   ", "image/jpeg", None),
        ("/absolute.jpg", "image/jpeg", None),
        ("photo\n.jpg", "image/jpeg", None),
        ("photo\x00.jpg", "image/jpeg", None),
        ("photo\x7f.jpg", "image/jpeg", None),
        ("я" * 513, "image/jpeg", None),
        ("photo.jpg", " ", None),
        ("photo.jpg", "image/jpeg", 0),
        ("photo.jpg", "image/jpeg", 901),
    ],
    ids=[
        "empty",
        "blank",
        "absolute",
        "newline",
        "nul",
        "delete",
        "over_1024_bytes",
        "blank_content_type",
        "zero_lifetime",
        "lifetime_over_settings",
    ],
)
def test_presign_rejects_invalid_input(
    key: str,
    content_type: str,
    expires_in_seconds: int | None,
) -> None:
    async def presign() -> None:
        async with open_object_storage(_settings()) as storage:
            await storage.presign_put(key, content_type, expires_in_seconds=expires_in_seconds)

    with pytest.raises(ValueError):
        asyncio.run(presign())


class FailingPresignClient:
    async def generate_presigned_url(self, *_args: Any, **_kwargs: Any) -> str:
        raise NoCredentialsError()


def test_presign_failure_is_a_dependency_failure_logged_without_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="app.core.storage")
    storage = ObjectStorage(
        client=object(),
        presign_client=FailingPresignClient(),
        bucket=BUCKET,
        presign_expire_seconds=900,
    )

    with pytest.raises(DependencyUnavailableError) as error:
        asyncio.run(storage.presign_put("photo.jpg", "image/jpeg"))

    assert error.value.dependency == "s3"
    assert "s3_presign_failed dependency=s3 cause=NoCredentialsError" in caplog.text
    assert SECRET not in caplog.text


def test_a_key_of_exactly_1024_bytes_is_accepted() -> None:
    async def presign() -> PresignedUpload:
        async with open_object_storage(_settings()) as storage:
            return await storage.presign_put("k" * 1024, "image/jpeg")

    assert asyncio.run(presign()).url


class FailingBucketClient:
    def __init__(self, error: Exception) -> None:
        self._error = error

    async def head_bucket(self, **_kwargs: Any) -> None:
        raise self._error


@pytest.mark.parametrize(
    "vendor_error",
    [
        ClientError({"Error": {"Code": "403", "Message": SECRET}}, "HeadBucket"),
        EndpointConnectionError(endpoint_url=INTERNAL_ENDPOINT),
    ],
)
def test_bucket_check_failure_is_a_dependency_failure(vendor_error: Exception) -> None:
    storage = ObjectStorage(
        client=FailingBucketClient(vendor_error),
        presign_client=object(),
        bucket=BUCKET,
        presign_expire_seconds=900,
    )

    with pytest.raises(DependencyUnavailableError) as error:
        asyncio.run(storage.check_bucket())

    assert error.value.dependency == "s3"
    assert error.value.__cause__ is vendor_error
    assert SECRET not in str(error.value)


async def _presign_get(settings: Settings, key: str, seconds: int) -> tuple[str, datetime]:
    async with open_object_storage(settings) as storage:
        return await storage.presign_get(key, expires_in_seconds=seconds)


def test_presigned_get_uses_the_public_endpoint_and_the_given_lifetime() -> None:
    before = datetime.now(UTC)

    url, expires_at = asyncio.run(_presign_get(_settings(), "exports/user/export.json", 300))

    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    assert f"{parsed.scheme}://{parsed.netloc}" == PUBLIC_ENDPOINT
    assert parsed.path == f"/{BUCKET}/exports/user/export.json"
    assert query["X-Amz-Expires"] == ["300"]
    assert query["X-Amz-SignedHeaders"] == ["host"]
    assert SECRET not in url
    assert (
        before + timedelta(seconds=299) <= expires_at <= datetime.now(UTC) + timedelta(seconds=300)
    )


def test_presigned_get_is_not_tied_to_the_upload_lifetime_setting() -> None:
    settings = _settings(S3_PRESIGN_EXPIRE_SECONDS=60)

    _, expires_at = asyncio.run(_presign_get(settings, "exports/user/export.json", 300))
    url, _ = asyncio.run(_presign_get(settings, "exports/user/export.json", 604_800))

    assert timedelta(seconds=290) < expires_at - datetime.now(UTC) <= timedelta(seconds=300)
    assert parse_qs(urlparse(url).query)["X-Amz-Expires"] == ["604800"]


def test_presigned_get_asks_the_store_for_a_json_download() -> None:
    url, _ = asyncio.run(_presign_get(_settings(), "exports/user/export.json", 300))

    query = parse_qs(urlparse(url).query)
    assert query["response-content-disposition"] == [
        'attachment; filename="kezin-data-export.json"'
    ]
    assert query["response-content-type"] == ["application/json; charset=utf-8"]


def test_a_worker_client_that_cannot_be_created_is_a_dependency_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def broken(_settings: Settings) -> Any:
        raise NoCredentialsError()
        yield

    monkeypatch.setattr("app.core.storage.open_object_storage", broken)

    async def scenario() -> None:
        async with WorkerObjectStorage(_settings).open():
            raise AssertionError("the client must not open")

    with pytest.raises(DependencyUnavailableError) as error:
        asyncio.run(scenario())

    assert error.value.dependency == "s3"


def test_an_error_of_the_job_passes_through_the_worker_storage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> None:
        async with WorkerObjectStorage(_settings).open():
            raise KeyError("job failure")

    with pytest.raises(KeyError):
        asyncio.run(scenario())


@pytest.mark.parametrize(
    ("key", "seconds"),
    [("", 300), ("/absolute.json", 300), ("export.json", 0), ("export.json", 604_801)],
)
def test_presigned_get_rejects_invalid_input(key: str, seconds: int) -> None:
    with pytest.raises(ValueError):
        asyncio.run(_presign_get(_settings(), key, seconds))


def test_presigned_get_failure_is_a_dependency_failure() -> None:
    storage = ObjectStorage(
        client=object(),
        presign_client=FailingPresignClient(),
        bucket=BUCKET,
        presign_expire_seconds=900,
    )

    with pytest.raises(DependencyUnavailableError) as error:
        asyncio.run(storage.presign_get("export.json", expires_in_seconds=300))

    assert error.value.dependency == "s3"


class RecordingObjectClient:
    def __init__(self, error: Exception | None = None) -> None:
        self._error = error
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def put_object(self, **kwargs: Any) -> None:
        self.calls.append(("put_object", kwargs))
        if self._error is not None:
            raise self._error

    async def delete_object(self, **kwargs: Any) -> None:
        self.calls.append(("delete_object", kwargs))
        if self._error is not None:
            raise self._error


def _storage(client: Any) -> ObjectStorage:
    return ObjectStorage(
        client=client, presign_client=object(), bucket=BUCKET, presign_expire_seconds=900
    )


def test_put_and_delete_address_the_bucket_and_the_key() -> None:
    client = RecordingObjectClient()
    storage = _storage(client)

    asyncio.run(storage.put_object("exports/a.json", b"{}", "application/json"))
    asyncio.run(storage.delete_object("exports/a.json"))

    assert client.calls == [
        (
            "put_object",
            {
                "Bucket": BUCKET,
                "Key": "exports/a.json",
                "Body": b"{}",
                "ContentType": "application/json",
            },
        ),
        ("delete_object", {"Bucket": BUCKET, "Key": "exports/a.json"}),
    ]


@pytest.mark.parametrize(
    "vendor_error",
    [
        ClientError({"Error": {"Code": "403", "Message": SECRET}}, "PutObject"),
        EndpointConnectionError(endpoint_url=INTERNAL_ENDPOINT),
    ],
)
def test_put_and_delete_failures_are_dependency_failures_logged_without_the_body(
    vendor_error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="app.core.storage")
    storage = _storage(RecordingObjectClient(vendor_error))

    with pytest.raises(DependencyUnavailableError) as put_error:
        asyncio.run(storage.put_object("a.json", b"synthetic-private-body", "application/json"))
    with pytest.raises(DependencyUnavailableError) as delete_error:
        asyncio.run(storage.delete_object("a.json"))

    assert put_error.value.dependency == delete_error.value.dependency == "s3"
    assert put_error.value.__cause__ is vendor_error
    assert "s3_put_failed dependency=s3" in caplog.text
    assert "s3_delete_failed dependency=s3" in caplog.text
    assert "synthetic-private-body" not in caplog.text
    assert SECRET not in caplog.text


def test_deleting_a_missing_object_is_not_an_error() -> None:
    missing = ClientError({"Error": {"Code": "NoSuchKey", "Message": "gone"}}, "DeleteObject")

    asyncio.run(_storage(RecordingObjectClient(missing)).delete_object("a.json"))


@pytest.mark.parametrize(("key", "content_type"), [("", "application/json"), ("a.json", " ")])
def test_put_rejects_invalid_input(key: str, content_type: str) -> None:
    client = RecordingObjectClient()

    with pytest.raises(ValueError):
        asyncio.run(_storage(client).put_object(key, b"{}", content_type))

    assert client.calls == []


@pytest.mark.parametrize("failing_step", ["storage", "body"])
def test_lifespan_releases_redis_and_the_engine_on_any_exit(
    monkeypatch: pytest.MonkeyPatch,
    failing_step: str,
) -> None:
    from contextlib import asynccontextmanager

    from fastapi import FastAPI

    from app import main

    released: list[str] = []

    class RecordingEngine:
        async def dispose(self) -> None:
            released.append("engine")

    class RecordingRedis:
        async def aclose(self) -> None:
            released.append("redis")

    @asynccontextmanager
    async def storage(_settings: Settings) -> Any:
        if failing_step == "storage":
            raise RuntimeError("synthetic storage failure")
        try:
            yield object()
        finally:
            released.append("storage")

    monkeypatch.setattr(main, "create_engine", lambda *_args, **_kwargs: RecordingEngine())
    monkeypatch.setattr(main, "create_session_maker", lambda _engine: object())
    monkeypatch.setattr(main.Redis, "from_url", lambda *_args, **_kwargs: RecordingRedis())
    monkeypatch.setattr(main, "open_object_storage", storage)

    async def run() -> None:
        async with main.lifespan(FastAPI()):
            raise RuntimeError("synthetic body failure")

    with pytest.raises(RuntimeError, match=f"synthetic {failing_step} failure"):
        asyncio.run(run())

    expected = ["redis", "engine"] if failing_step == "storage" else ["storage", "redis", "engine"]
    assert released == expected
