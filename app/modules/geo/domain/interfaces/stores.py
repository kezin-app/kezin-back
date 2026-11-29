from typing import Protocol

from app.common.integrations.geocoding import GeocodingMatch


class GeoCacheStore(Protocol):
    """The Redis cache of geocoding answers (geo.md §2).

    A Redis failure raises `DependencyUnavailableError("redis")`; a stored value that cannot be
    read back is a miss.
    """

    async def get_search(self, key: str) -> list[GeocodingMatch] | None: ...

    async def put_search(
        self, key: str, matches: list[GeocodingMatch], ttl_seconds: int
    ) -> None: ...
