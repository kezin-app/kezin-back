from typing import Annotated

from fastapi import Depends
from redis.asyncio import Redis

from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.clock import utc_now
from app.common.contracts.catalogs import CatalogReader
from app.common.integrations.geocoding import GeocodingProvider
from app.common.rate_limit.exceptions import RateLimitedError
from app.common.rate_limit.hashing import IdentifierHasher
from app.common.rate_limit.store import RedisRollingWindowCounter
from app.core.authentication import CurrentUserIdDep, require_staff_roles
from app.core.dependencies import get_catalog_reader, get_geocoding_provider
from app.core.redis import get_redis
from app.core.security import get_identifier_hasher
from app.modules.geo.application.use_cases.reverse_geocode import ReverseGeocodeUseCase
from app.modules.geo.application.use_cases.search_addresses import SearchAddressesUseCase
from app.modules.geo.domain.rules.rate_limit import (
    GEO_REQUEST_LIMIT,
    GEO_WINDOW,
    geo_rate_limit_key,
    geo_staff_rate_limit_key,
)
from app.modules.geo.infrastructure.redis.redis_geo_cache_store import RedisGeoCacheStore


def search_addresses_use_case(
    provider: GeocodingProvider = Depends(get_geocoding_provider),
    catalogs: CatalogReader = Depends(get_catalog_reader),
    redis: Redis = Depends(get_redis),
) -> SearchAddressesUseCase:
    return SearchAddressesUseCase(provider, catalogs, RedisGeoCacheStore(redis))


SearchAddressesUseCaseDep = Annotated[SearchAddressesUseCase, Depends(search_addresses_use_case)]


def reverse_geocode_use_case(
    provider: GeocodingProvider = Depends(get_geocoding_provider),
    redis: Redis = Depends(get_redis),
) -> ReverseGeocodeUseCase:
    return ReverseGeocodeUseCase(provider, RedisGeoCacheStore(redis))


ReverseGeocodeUseCaseDep = Annotated[ReverseGeocodeUseCase, Depends(reverse_geocode_use_case)]


async def geo_rate_limit(
    user_id: CurrentUserIdDep,
    redis: Redis = Depends(get_redis),
    hasher: IdentifierHasher = Depends(get_identifier_hasher),
) -> None:
    """One counter for both geo operations: 30 requests per rolling minute per user (Q-E7-1).

    Runs after authentication (a guest gets 401) and before the cache, so cached answers count
    too. The counter key holds only an HMAC of the user id; the limit never reaches the provider.
    A Redis failure is `DEPENDENCY_UNAVAILABLE`: the limit is never skipped.
    """
    await _count_request(redis, geo_rate_limit_key(hasher.digest(str(user_id))))


# The staff address search serves the place editor, which Support does not have (BRQ-13 S6, R11).
PlaceEditorDep = Annotated[
    StaffPrincipal,
    Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR)),
]


async def admin_geo_rate_limit(
    staff: PlaceEditorDep,
    redis: Redis = Depends(get_redis),
    hasher: IdentifierHasher = Depends(get_identifier_hasher),
) -> None:
    """30 requests per rolling minute per staff account, with the rules of `geo_rate_limit`."""
    await _count_request(redis, geo_staff_rate_limit_key(hasher.digest(str(staff.user_id))))


async def _count_request(redis: Redis, key: str) -> None:
    retry_at = await RedisRollingWindowCounter(redis).hit(
        [key], limit=GEO_REQUEST_LIMIT, window=GEO_WINDOW, now=utc_now()
    )
    if retry_at is not None:
        raise RateLimitedError(retry_at=retry_at, counter="geo")
