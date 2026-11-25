import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError, NoCredentialsError

from app.common.exceptions.base import DependencyUnavailableError
from app.core.config import Settings
from app.core.storage import ObjectStorage, PresignedUpload, open_object_storage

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
