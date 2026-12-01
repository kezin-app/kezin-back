from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from app.core.storage import WorkerObjectStorage
from app.modules.media.domain.interfaces.integrations import (
    MediaFileStorage,
    MediaFileStorageSource,
)
from app.modules.media.infrastructure.integrations.s3_media_file_storage import S3MediaFileStorage


class S3MediaFileSource(MediaFileStorageSource):
    """One store client per job run, over the worker's settings."""

    def __init__(self, storage: WorkerObjectStorage) -> None:
        self._storage = storage

    @asynccontextmanager
    async def open(self) -> AsyncIterator[MediaFileStorage]:
        async with self._storage.open() as store:
            yield S3MediaFileStorage(store)
