from typing import Protocol


class ImageUrlSigner(Protocol):
    async def sign_get(self, object_key: str, *, ttl_seconds: int) -> str:
        """A short-lived GET URL for one private object, shown inline."""
        ...
