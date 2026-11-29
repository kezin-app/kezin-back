import logging

from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.geocoding import GeocodingProvider
from app.common.localization.service import get_locale
from app.modules.geo.application.dto import ReverseGeocodeDto
from app.modules.geo.domain.exceptions import MapProviderUnavailableError
from app.modules.geo.domain.interfaces.stores import GeoCacheStore, ReverseCacheEntry
from app.modules.geo.domain.rules.reverse_geocode import (
    REVERSE_CACHE_TTL_SECONDS,
    reverse_cache_key,
    round_coordinate,
    usable_address,
)

logger = logging.getLogger(__name__)


class ReverseGeocodeUseCase:
    """`geo_reverse_geocode` (geo.yaml; BRQ-14 S3.2, R7, R8, A5, A6, AC8, AC9).

    Order: round the point to 5 decimals, read the cache, call the provider on a miss, write the
    cache (an answer without an address is cached as such). Only the rounded point and the
    language reach the provider; neither is logged. A cache failure is logged and the provider
    answers; a provider failure is `MAP_PROVIDER_UNAVAILABLE` and is never cached.
    """

    def __init__(self, provider: GeocodingProvider, cache: GeoCacheStore) -> None:
        self._provider = provider
        self._cache = cache

    async def execute(self, *, lat: float, lng: float) -> ReverseGeocodeDto:
        point_lat = round_coordinate(lat)
        point_lng = round_coordinate(lng)
        language = get_locale()
        key = reverse_cache_key(point_lat, point_lng, language)
        entry = await self._read_cache(key)
        if entry is None:
            entry = ReverseCacheEntry(
                address_text=await self._reverse_provider(point_lat, point_lng, language)
            )
            await self._write_cache(key, entry)
        return ReverseGeocodeDto(lat=point_lat, lng=point_lng, address_text=entry.address_text)

    async def _read_cache(self, key: str) -> ReverseCacheEntry | None:
        try:
            entry = await self._cache.get_reverse(key)
        except DependencyUnavailableError:
            logger.warning("geo_cache_unavailable operation=read")
            return None
        if entry is None or entry.address_text is None:
            return entry
        if usable_address(entry.address_text) is None:
            logger.warning("geo_cache_entry_unusable")
            return None
        return entry

    async def _write_cache(self, key: str, entry: ReverseCacheEntry) -> None:
        try:
            await self._cache.put_reverse(key, entry, REVERSE_CACHE_TTL_SECONDS)
        except DependencyUnavailableError:
            logger.warning("geo_cache_unavailable operation=write")

    async def _reverse_provider(self, lat: float, lng: float, language: str) -> str | None:
        try:
            found = await self._provider.reverse(lat, lng, language)
        except DependencyUnavailableError as exc:
            raise MapProviderUnavailableError() from exc
        return usable_address(found)
