from app.core.storage import ObjectStorage
from app.modules.media.domain.interfaces.integrations import MediaFileStorage


class S3MediaFileStorage(MediaFileStorage):
    """Media files in the platform bucket (media-design.md "Storage layout")."""

    def __init__(self, storage: ObjectStorage) -> None:
        self._storage = storage

    async def size_of(self, object_key: str) -> int | None:
        return await self._storage.head_object_size(object_key)

    async def read(self, object_key: str, limit_bytes: int) -> bytes:
        size = limit_bytes
        return await self._storage.get_object_bytes(object_key, max_bytes=size)

    async def write(self, object_key: str, body: bytes, content_type: str) -> None:
        await self._storage.put_object(object_key, body, content_type)

    async def delete(self, object_key: str) -> None:
        await self._storage.delete_object(object_key)
