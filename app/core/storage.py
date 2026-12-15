"""S3 object storage client (CAP-14).

The API talks to the store on `S3_ENDPOINT_URL` (in-network) and hands clients presigned URLs on
`S3_PUBLIC_ENDPOINT_URL`. A presigned URL is signed for the host it names, so the presign client
is configured with the public endpoint; signing is local and makes no request.
"""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import Any

from aiobotocore.config import AioConfig
from aiobotocore.session import get_session
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import Request

from app.common.exceptions.base import DependencyUnavailableError
from app.core.config import Settings, get_settings

S3_DEPENDENCY = "s3"
S3_CONNECT_TIMEOUT_SECONDS = 5
S3_READ_TIMEOUT_SECONDS = 10
S3_MAX_ATTEMPTS = 3
MAX_OBJECT_KEY_BYTES = 1024
_MISSING_OBJECT_CODES = frozenset({"NoSuchKey", "404"})
# The longest lifetime S3 accepts for a SigV4 presigned URL.
S3_MAX_PRESIGN_SECONDS = 7 * 24 * 60 * 60
DOWNLOAD_CONTENT_DISPOSITION = 'attachment; filename="kezin-data-export.json"'
# The charset is explicit: a browser that views the file (not downloads it) otherwise reads the
# UTF-8 body as Latin-1 and shows Cyrillic and Kazakh text as mojibake.
DOWNLOAD_CONTENT_TYPE = "application/json; charset=utf-8"

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PresignedUpload:
    """What a client needs to upload one object: `PUT url` with exactly `headers`."""

    url: str
    headers: MappingProxyType[str, str]
    expires_at: datetime
    method: str = "PUT"


def s3_client_config() -> AioConfig:
    # SigV4 binds the signed headers (host, content type) and the expiry into the URL. Checksums
    # only when an operation requires them: the store and browsers then accept a plain presigned
    # PUT without flexible-checksum headers or query parameters.
    return AioConfig(
        signature_version="s3v4",
        s3={"addressing_style": "path"},
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
        retries={"max_attempts": S3_MAX_ATTEMPTS, "mode": "standard"},
        connect_timeout=S3_CONNECT_TIMEOUT_SECONDS,
        read_timeout=S3_READ_TIMEOUT_SECONDS,
    )


class ObjectStorage:
    def __init__(
        self,
        *,
        client: Any,
        presign_client: Any,
        bucket: str,
        presign_expire_seconds: int,
    ) -> None:
        self._client = client
        self._presign_client = presign_client
        self.bucket = bucket
        self._presign_expire_seconds = presign_expire_seconds

    async def presign_put(
        self,
        key: str,
        content_type: str,
        *,
        expires_in_seconds: int | None = None,
        content_length: int | None = None,
    ) -> PresignedUpload:
        """A PUT URL on the public endpoint bound to `content_type`, valid for the given time.

        The store refuses an upload with another `Content-Type` and any upload after expiry. With
        `content_length` the length is signed too: the store refuses a body of another size, and
        the client must send `Content-Length` with that value.
        """
        _validate_object_key(key)
        if not content_type.strip():
            raise ValueError("content type must be non-empty")
        expires_in = (
            self._presign_expire_seconds if expires_in_seconds is None else expires_in_seconds
        )
        if not 0 < expires_in <= self._presign_expire_seconds:
            raise ValueError(
                f"presigned URL lifetime must be between 1 and {self._presign_expire_seconds} "
                "seconds (S3_PRESIGN_EXPIRE_SECONDS)"
            )
        if content_length is not None and content_length < 1:
            raise ValueError("content length must be at least 1")
        params: dict[str, Any] = {"Bucket": self.bucket, "Key": key, "ContentType": content_type}
        headers = {"Content-Type": content_type}
        if content_length is not None:
            params["ContentLength"] = content_length
            headers["Content-Length"] = str(content_length)
        issued_at = datetime.now(UTC)
        try:
            url = await self._presign_client.generate_presigned_url(
                "put_object",
                Params=params,
                ExpiresIn=expires_in,
                HttpMethod="PUT",
            )
        except (BotoCoreError, ClientError) as exc:
            logger.warning(
                "s3_presign_failed dependency=%s cause=%s",
                S3_DEPENDENCY,
                type(exc).__name__,
            )
            raise DependencyUnavailableError(S3_DEPENDENCY) from exc
        return PresignedUpload(
            url=url,
            headers=MappingProxyType(headers),
            expires_at=issued_at + timedelta(seconds=expires_in),
        )

    async def put_object(self, key: str, body: bytes, content_type: str) -> None:
        """Store `body` at `key`, replacing an object already there. The body is never logged."""
        _validate_object_key(key)
        if not content_type.strip():
            raise ValueError("content type must be non-empty")
        try:
            await self._client.put_object(
                Bucket=self.bucket, Key=key, Body=body, ContentType=content_type
            )
        except (BotoCoreError, ClientError) as exc:
            logger.warning(
                "s3_put_failed dependency=%s cause=%s", S3_DEPENDENCY, type(exc).__name__
            )
            raise DependencyUnavailableError(S3_DEPENDENCY) from exc

    async def delete_object(self, key: str) -> None:
        """Delete the object at `key`. A missing object is not an error."""
        _validate_object_key(key)
        try:
            await self._client.delete_object(Bucket=self.bucket, Key=key)
        except (BotoCoreError, ClientError) as exc:
            if (
                isinstance(exc, ClientError)
                and exc.response.get("Error", {}).get("Code") in _MISSING_OBJECT_CODES
            ):
                return
            logger.warning(
                "s3_delete_failed dependency=%s cause=%s", S3_DEPENDENCY, type(exc).__name__
            )
            raise DependencyUnavailableError(S3_DEPENDENCY) from exc

    async def head_object_size(self, key: str) -> int | None:
        """The size in bytes of the object at `key`, or `None` when there is none."""
        _validate_object_key(key)
        try:
            response = await self._client.head_object(Bucket=self.bucket, Key=key)
        except (BotoCoreError, ClientError) as exc:
            if (
                isinstance(exc, ClientError)
                and exc.response.get("Error", {}).get("Code") in _MISSING_OBJECT_CODES
            ):
                return None
            logger.warning(
                "s3_head_failed dependency=%s cause=%s", S3_DEPENDENCY, type(exc).__name__
            )
            raise DependencyUnavailableError(S3_DEPENDENCY) from exc
        return int(response["ContentLength"])

    async def get_object_bytes(self, key: str, *, max_bytes: int) -> bytes:
        """The first `max_bytes` bytes of the object at `key`; the body is never logged. A
        missing object raises `DependencyUnavailableError` like any other store failure: callers
        check `head_object_size` first."""
        _validate_object_key(key)
        if max_bytes < 1:
            raise ValueError("max_bytes must be at least 1")
        try:
            response = await self._client.get_object(
                Bucket=self.bucket, Key=key, Range=f"bytes=0-{max_bytes - 1}"
            )
            async with response["Body"] as stream:
                return bytes(await stream.read())
        except (BotoCoreError, ClientError) as exc:
            logger.warning(
                "s3_get_failed dependency=%s cause=%s", S3_DEPENDENCY, type(exc).__name__
            )
            raise DependencyUnavailableError(S3_DEPENDENCY) from exc

    async def presign_get(
        self, key: str, *, expires_in_seconds: int, inline: bool = False
    ) -> tuple[str, datetime]:
        """A GET URL on the public endpoint for one private object, with the time it stops
        working. It asks the store to serve the object as a JSON download, unless `inline` is
        set: then the store serves the object as stored (an image shown in place). The lifetime
        is not tied to `S3_PRESIGN_EXPIRE_SECONDS`; it is at most the 7 days S3 allows. Nothing
        is requested."""
        _validate_object_key(key)
        if not 0 < expires_in_seconds <= S3_MAX_PRESIGN_SECONDS:
            raise ValueError(
                f"presigned URL lifetime must be between 1 and {S3_MAX_PRESIGN_SECONDS} seconds"
            )
        issued_at = datetime.now(UTC)
        try:
            url = await self._presign_client.generate_presigned_url(
                "get_object",
                Params=(
                    {"Bucket": self.bucket, "Key": key}
                    if inline
                    else {
                        "Bucket": self.bucket,
                        "Key": key,
                        "ResponseContentDisposition": DOWNLOAD_CONTENT_DISPOSITION,
                        "ResponseContentType": DOWNLOAD_CONTENT_TYPE,
                    }
                ),
                ExpiresIn=expires_in_seconds,
                HttpMethod="GET",
            )
        except (BotoCoreError, ClientError) as exc:
            logger.warning(
                "s3_presign_failed dependency=%s cause=%s",
                S3_DEPENDENCY,
                type(exc).__name__,
            )
            raise DependencyUnavailableError(S3_DEPENDENCY) from exc
        return url, issued_at + timedelta(seconds=expires_in_seconds)

    async def check_bucket(self) -> None:
        """Raise `DependencyUnavailableError("s3")` unless the bucket exists and the credentials
        may use it. The vendor error stays only as the cause; it carries no credentials."""
        try:
            await self._client.head_bucket(Bucket=self.bucket)
        except (BotoCoreError, ClientError) as exc:
            raise DependencyUnavailableError(S3_DEPENDENCY) from exc


def _validate_object_key(key: str) -> None:
    if not key.strip():
        raise ValueError("object key must not be empty or blank")
    if key.startswith("/"):
        raise ValueError("object key must be relative")
    if any(ord(character) < 0x20 or ord(character) == 0x7F for character in key):
        raise ValueError("object key must not contain control characters")
    if len(key.encode()) > MAX_OBJECT_KEY_BYTES:
        raise ValueError(f"object key must be at most {MAX_OBJECT_KEY_BYTES} bytes")


@asynccontextmanager
async def open_object_storage(settings: Settings) -> AsyncIterator[ObjectStorage]:
    session = get_session()

    def create_client(endpoint_url: str) -> Any:
        return session.create_client(
            "s3",
            endpoint_url=endpoint_url,
            region_name=settings.s3_region,
            aws_access_key_id=settings.aws_access_key_id,
            aws_secret_access_key=settings.aws_secret_access_key,
            config=s3_client_config(),
        )

    async with AsyncExitStack() as stack:
        client = await stack.enter_async_context(create_client(settings.s3_endpoint_url))
        presign_client = client
        if settings.s3_public_endpoint_url != settings.s3_endpoint_url:
            presign_client = await stack.enter_async_context(
                create_client(settings.s3_public_endpoint_url),
            )
        yield ObjectStorage(
            client=client,
            presign_client=presign_client,
            bucket=settings.s3_bucket,
            presign_expire_seconds=settings.s3_presign_expire_seconds,
        )


def get_object_storage(request: Request) -> ObjectStorage:
    return request.app.state.object_storage


class WorkerObjectStorage:
    """Object storage for jobs. The worker has no `app.state`, so a job opens one client from
    the settings for its run with `open()`; nothing connects until the job uses the store."""

    def __init__(self, settings_for: Callable[[], Settings] = get_settings) -> None:
        self._settings_for = settings_for

    @asynccontextmanager
    async def open(self) -> AsyncIterator[ObjectStorage]:
        """One client for the whole run. A client that cannot be created is
        `DependencyUnavailableError("s3")`; errors raised by the job itself pass through."""
        async with AsyncExitStack() as stack:
            try:
                storage = await stack.enter_async_context(open_object_storage(self._settings_for()))
            except (BotoCoreError, ClientError, OSError) as exc:
                logger.warning(
                    "s3_client_failed dependency=%s cause=%s", S3_DEPENDENCY, type(exc).__name__
                )
                raise DependencyUnavailableError(S3_DEPENDENCY) from exc
            yield storage
