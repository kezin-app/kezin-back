from contextlib import AbstractAsyncContextManager
from typing import Protocol

from app.modules.media.domain.entities import ProcessedImage, UploadTarget


class ImageUrlSigner(Protocol):
    async def sign_get(self, object_key: str, *, ttl_seconds: int) -> str:
        """A short-lived GET URL for one private object, shown inline."""
        ...


class UploadUrlSigner(Protocol):
    async def sign_put(
        self, object_key: str, *, content_type: str, content_length: int, ttl_seconds: int
    ) -> UploadTarget:
        """A PUT URL bound to the content type and length; nothing is requested."""
        ...


class MediaFileStorage(Protocol):
    async def size_of(self, object_key: str) -> int | None:
        """The stored size, or `None` when there is no object."""
        ...

    async def read(self, object_key: str, limit_bytes: int) -> bytes:
        """At most `limit_bytes` bytes of the object."""
        ...

    async def write(self, object_key: str, body: bytes, content_type: str) -> None: ...

    async def delete(self, object_key: str) -> None:
        """Delete the object; a missing object is not an error."""
        ...


class ImageProcessor(Protocol):
    def process(self, data: bytes) -> ProcessedImage:
        """Decode, apply the orientation, strip all metadata and re-encode (JPEG and HEIC to
        JPEG, PNG to PNG). Raises `UnsupportedImageFormat` or `UnreadableImage`. CPU-bound: call
        it off the event loop."""
        ...


class CdnPurger(Protocol):
    async def purge(self, object_key: str) -> None:
        """Ask the CDN to drop a public path (BRQ-11 AC11); a failure raises
        `DependencyUnavailableError` so the job retries."""
        ...


class MediaFileStorageSource(Protocol):
    """Opens the file storage for the duration of one job run (a worker has no request)."""

    def open(self) -> AbstractAsyncContextManager[MediaFileStorage]: ...
