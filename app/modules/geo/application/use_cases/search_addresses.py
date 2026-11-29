import logging
from uuid import UUID

from app.common.contracts.catalogs import CatalogReader
from app.common.exceptions.base import DependencyUnavailableError
from app.common.integrations.geocoding import BoundingBox, GeocodingMatch, GeocodingProvider
from app.common.localization.service import get_locale
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.utils import build_pagination_meta
from app.modules.geo.application.dto import AddressSearchPageDto
from app.modules.geo.domain.exceptions import (
    CityInvalidError,
    MapProviderUnavailableError,
    SearchTextInvalidError,
)
from app.modules.geo.domain.interfaces.stores import GeoCacheStore
from app.modules.geo.domain.rules.address_search import (
    MAX_RESULTS,
    SEARCH_CACHE_TTL_SECONDS,
    SORT_KEYS,
    clean_search_text,
    effective_limit,
    is_usable_match,
    is_valid_search_text,
    search_cache_key,
)

logger = logging.getLogger(__name__)


class SearchAddressesUseCase:
    """`geo_search_addresses` (geo.yaml; BRQ-14 S3.2, R7, A5, A6, AC8, AC9; BRQ-04 S7.5, A21).

    Order: validate, resolve the city and its bbox, answer pages above 1 with an empty page
    (D-30), read the cache, call the provider, write the cache. Only the text, the language and
    the bbox reach the provider; the text is never logged. A cache failure is logged and the
    provider answers; a provider failure is `MAP_PROVIDER_UNAVAILABLE` and is never cached.
    """

    def __init__(
        self,
        provider: GeocodingProvider,
        catalogs: CatalogReader,
        cache: GeoCacheStore,
    ) -> None:
        self._provider = provider
        self._catalogs = catalogs
        self._cache = cache

    async def execute(
        self,
        *,
        text: str,
        city_id: UUID | None,
        page_number: int,
        limit: int,
        sort_key: str,
    ) -> AddressSearchPageDto:
        cleaned_text = clean_search_text(text)
        if not is_valid_search_text(cleaned_text):
            raise SearchTextInvalidError()
        if sort_key not in SORT_KEYS:
            raise InvalidSortKeyError(sort_key, list(SORT_KEYS))
        page_limit = effective_limit(limit)
        language = get_locale()
        bbox, bbox_city_id = await self._resolve_city(city_id, language)
        if page_number > 1:
            return AddressSearchPageDto(
                items=(),
                pagination=build_pagination_meta(page=page_number, limit=page_limit, total_items=0),
            )
        key = search_cache_key(cleaned_text, language, bbox_city_id)
        matches = await self._read_cache(key)
        if matches is None:
            matches = await self._search_provider(cleaned_text, language, bbox)
            await self._write_cache(key, matches)
        return AddressSearchPageDto(
            items=tuple(matches[:page_limit]),
            pagination=build_pagination_meta(
                page=page_number, limit=page_limit, total_items=len(matches)
            ),
        )

    async def _resolve_city(
        self, city_id: UUID | None, language: str
    ) -> tuple[BoundingBox | None, UUID | None]:
        if city_id is not None:
            # Fail closed: a catalog failure here propagates as DEPENDENCY_UNAVAILABLE.
            city = (await self._catalogs.get_cities([city_id], language)).get(city_id)
            if city is None or not city.is_active:
                raise CityInvalidError()
            bbox = await self._catalogs.get_city_bbox(city_id)
            return bbox, city_id if bbox is not None else None
        try:
            default_city_id = await self._catalogs.get_default_city_id()
            bbox = await self._catalogs.get_city_bbox(default_city_id)
        except DependencyUnavailableError:
            # BRQ-04 A21: the search stays usable without the catalog.
            logger.warning("geo_catalog_unavailable search_runs_without_bbox=true")
            return None, None
        return bbox, default_city_id if bbox is not None else None

    async def _read_cache(self, key: str) -> list[GeocodingMatch] | None:
        try:
            cached = await self._cache.get_search(key)
        except DependencyUnavailableError:
            logger.warning("geo_cache_unavailable operation=read")
            return None
        if cached is None or all(is_usable_match(match) for match in cached):
            return cached
        logger.warning("geo_cache_entry_unusable")
        return None

    async def _write_cache(self, key: str, matches: list[GeocodingMatch]) -> None:
        try:
            await self._cache.put_search(key, matches, SEARCH_CACHE_TTL_SECONDS)
        except DependencyUnavailableError:
            logger.warning("geo_cache_unavailable operation=write")

    async def _search_provider(
        self, text: str, language: str, bbox: BoundingBox | None
    ) -> list[GeocodingMatch]:
        try:
            found = await self._provider.search(text, language, bbox, MAX_RESULTS)
        except DependencyUnavailableError as exc:
            raise MapProviderUnavailableError() from exc
        return [match for match in found if is_usable_match(match)][:MAX_RESULTS]
