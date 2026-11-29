from app.core.storage import ObjectStorage
from app.modules.media.domain.interfaces.integrations import ImageUrlSigner


class S3ImageUrlSigner(ImageUrlSigner):
    """Signed GET URLs over the platform S3 client; nothing is requested while signing."""

    def __init__(self, storage: ObjectStorage) -> None:
        self._storage = storage

    async def sign_get(self, object_key: str, *, ttl_seconds: int) -> str:
        url, _ = await self._storage.presign_get(
            object_key, expires_in_seconds=ttl_seconds, inline=True
        )
        return url
