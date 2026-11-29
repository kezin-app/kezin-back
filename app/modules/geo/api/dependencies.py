from typing import Annotated

from fastapi import Depends
from redis.asyncio import Redis

from app.common.contracts.catalogs import CatalogReader
from app.common.integrations.geocoding import GeocodingProvider
from app.core.dependencies import get_catalog_reader, get_geocoding_provider
from app.core.redis import get_redis
from app.modules.geo.application.use_cases.search_addresses import SearchAddressesUseCase
from app.modules.geo.infrastructure.redis.redis_geo_cache_store import RedisGeoCacheStore


def search_addresses_use_case(
    provider: GeocodingProvider = Depends(get_geocoding_provider),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    redis: Redis = Depends(get_redis),
) -> SearchAddressesUseCase:
    return SearchAddressesUseCase(provider, catalogs, RedisGeoCacheStore(redis))


SearchAddressesUseCaseDep = Annotated[SearchAddressesUseCase, Depends(search_addresses_use_case)]
