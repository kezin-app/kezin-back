from typing import Protocol

from app.modules.media.domain.entities import UploadTarget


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
