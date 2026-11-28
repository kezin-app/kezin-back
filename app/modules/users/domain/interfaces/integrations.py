from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Protocol


class AvatarStorage(Protocol):
    async def save_avatar(
        self,
        *,
        user_id: str,
        filename: str,
        content_type: str,
        content: bytes,
    ) -> tuple[str, str]: ...

    async def delete_avatar(self, *, object_key: str) -> None: ...


class DataExportStorage(Protocol):
    """The private object store of the export files. A store that cannot be reached raises
    `DependencyUnavailableError`."""

    async def put_object(self, key: str, body: bytes, content_type: str) -> None: ...

    async def delete_object(self, key: str) -> None:
        """Deletes the object; a missing object is not an error."""
        ...


class DataExportLinkSigner(Protocol):
    """Signs a short-lived download URL for one private export file."""

    async def presign_get(self, key: str, *, expires_in_seconds: int) -> tuple[str, datetime]:
        """The URL and the time it stops working."""
        ...


class DataExportStorageSource(Protocol):
    """Where a job gets its store from: one client for the whole run."""

    def open(self) -> AbstractAsyncContextManager[DataExportStorage]:
        """Opens the client; it is closed when the run ends. A client that cannot be created
        raises `DependencyUnavailableError`."""
        ...
