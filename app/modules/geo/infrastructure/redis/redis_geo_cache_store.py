"""Geocoding cache in Redis (geo.md §2).

Keys are built by the use case from a hash; a value is a JSON list of matches. No key or value
is logged.
"""

import json
import logging
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.geocoding import GeocodingMatch, GeocodingMatchKind

logger = logging.getLogger(__name__)

_DEPENDENCY = "redis"


def _encode(matches: list[GeocodingMatch]) -> str:
    return json.dumps(
        [
            {
                "label": match.label,
                "kind": match.kind.value,
                "address_text": match.address_text,
                "lat": match.lat,
                "lng": match.lng,
            }
            for match in matches
        ],
        ensure_ascii=False,
    )


def _decode(raw: Any) -> list[GeocodingMatch] | None:
    try:
        entries = json.loads(raw)
        return [
            GeocodingMatch(
                label=str(entry["label"]),
                kind=GeocodingMatchKind(entry["kind"]),
                address_text=str(entry["address_text"]),
                lat=float(entry["lat"]),
                lng=float(entry["lng"]),
            )
            for entry in entries
        ]
    except ValueError, KeyError, TypeError:
        logger.warning("geo_cache_entry_unreadable")
        return None


class RedisGeoCacheStore:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def get_search(self, key: str) -> list[GeocodingMatch] | None:
        try:
            raw = await self._redis.get(key)
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
        if raw is None:
            return None
        return _decode(raw)

    async def put_search(self, key: str, matches: list[GeocodingMatch], ttl_seconds: int) -> None:
        try:
            await self._redis.set(key, _encode(matches), ex=ttl_seconds)
        except RedisError as exc:
            raise DependencyUnavailableError(_DEPENDENCY) from exc
