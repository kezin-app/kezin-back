from app.core.storage import ObjectStorage
from app.modules.media.domain.entities import UploadTarget
from app.modules.media.domain.interfaces.integrations import UploadUrlSigner


class S3UploadUrlSigner(UploadUrlSigner):
    """Presigned PUT over the platform S3 client; the store enforces the signed headers."""

    def __init__(self, storage: ObjectStorage) -> None:
        self._storage = storage

    async def sign_put(
        self, object_key: str, *, content_type: str, content_length: int, ttl_seconds: int
    ) -> UploadTarget:
        upload = await self._storage.presign_put(
            object_key,
            content_type,
            expires_in_seconds=ttl_seconds,
            content_length=content_length,
        )
        return UploadTarget(
            url=upload.url,
            method=upload.method,
            headers=dict(upload.headers),
            expires_at=upload.expires_at,
        )
