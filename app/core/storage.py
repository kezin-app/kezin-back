"""S3 object storage client (CAP-14).

The API talks to the store on `S3_ENDPOINT_URL` (in-network) and hands clients presigned URLs on
`S3_PUBLIC_ENDPOINT_URL`. A presigned URL is signed for the host it names, so the presign client
is configured with the public endpoint; signing is local and makes no request.
"""

import logging
from collections.abc import AsyncIterator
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
from app.core.config import Settings

S3_DEPENDENCY = "s3"
S3_CONNECT_TIMEOUT_SECONDS = 5
S3_READ_TIMEOUT_SECONDS = 10
S3_MAX_ATTEMPTS = 3
MAX_OBJECT_KEY_BYTES = 1024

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
    ) -> PresignedUpload:
        """A PUT URL on the public endpoint bound to `content_type`, valid for the given time.

        The store refuses an upload with another `Content-Type` and any upload after expiry.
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
        issued_at = datetime.now(UTC)
        try:
            url = await self._presign_client.generate_presigned_url(
                "put_object",
                Params={"Bucket": self.bucket, "Key": key, "ContentType": content_type},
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
            headers=MappingProxyType({"Content-Type": content_type}),
            expires_at=issued_at + timedelta(seconds=expires_in),
        )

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
