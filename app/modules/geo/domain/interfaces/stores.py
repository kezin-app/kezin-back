from dataclasses import dataclass
from typing import Protocol

from app.common.integrations.geocoding import GeocodingMatch


@dataclass(frozen=True, slots=True)
class ReverseCacheEntry:
    """A cached reverse answer; `address_text` is `None` when the provider found no address."""

    address_text: str | None


class GeoCacheStore(Protocol):
    """The Redis cache of geocoding answers (geo.md §2).

    A Redis failure raises `DependencyUnavailableError("redis")`; a stored value that cannot be
    read back is a miss.
    """

    async def get_search(self, key: str) -> list[GeocodingMatch] | None: ...

    async def put_search(
        self, key: str, matches: list[GeocodingMatch], ttl_seconds: int
    ) -> None: ...

    async def get_reverse(self, key: str) -> ReverseCacheEntry | None: ...

    async def put_reverse(self, key: str, entry: ReverseCacheEntry, ttl_seconds: int) -> None: ...
