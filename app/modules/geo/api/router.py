from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.common.pagination.schemas import SortingMethod
from app.core.authentication import CurrentUserIdDep
from app.modules.geo.api.dependencies import (
    ReverseGeocodeUseCaseDep,
    SearchAddressesUseCaseDep,
    geo_rate_limit,
)
from app.modules.geo.api.schemas import GeoAddressResultPageResponse, GeoReverseResponse

router = APIRouter(prefix="/geo", tags=["geo"], dependencies=[Depends(geo_rate_limit)])

# Contract headers of the geo operations; `Accept-Language` is read by the locale middleware.
AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
ClientPlatformHeader = Annotated[
    Literal["ios", "android", "web"] | None,
    Header(
        alias="X-Client-Platform",
        description="Client platform, used for the version gate and per-platform config.",
    ),
]
AppVersionHeader = Annotated[
    str | None,
    Header(
        alias="X-App-Version",
        pattern=r"^\d+\.\d+\.\d+$",
        description="Installed app version (semver). Trace BRQ-01 S9, R15.",
    ),
]


@router.get(
    "/search",
    operation_id="geo_search_addresses",
    response_model=GeoAddressResultPageResponse,
    summary="Search addresses (geocoding)",
)
async def geo_search_addresses(
    user_id: CurrentUserIdDep,
    use_case: SearchAddressesUseCaseDep,
    q: Annotated[str, Query(min_length=2, max_length=200, description="Search text.")],
    city_id: Annotated[
        UUID | None,
        Query(
            description="City whose bounding box biases the search; the default city when omitted."
        ),
    ] = None,
    page_number: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    sorting_method: Annotated[SortingMethod, Query()] = SortingMethod.DESC,
    sort_key: Annotated[
        str,
        Query(
            min_length=1,
            description=(
                "Column to sort by; each operation lists its allowed values. "
                "Invalid → INVALID_SORT_KEY (422)."
            ),
        ),
    ] = "relevance",
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> GeoAddressResultPageResponse:
    """Signed-in only (Q-GEO-2). Only the text, the language and the city bbox reach the
    provider (BRQ-14 R7); `limit` is capped at 10 and only page 1 holds items (D-30)."""
    result = await use_case.execute(
        text=q,
        city_id=city_id,
        page_number=page_number,
        limit=limit,
        sort_key=sort_key,
    )
    return GeoAddressResultPageResponse.from_dto(result)


@router.get(
    "/reverse",
    operation_id="geo_reverse_geocode",
    response_model=GeoReverseResponse,
    summary="Reverse geocode a pin",
)
async def geo_reverse_geocode(
    user_id: CurrentUserIdDep,
    use_case: ReverseGeocodeUseCaseDep,
    lat: Annotated[float, Query(ge=-90, le=90, description="Pin latitude.")],
    lng: Annotated[float, Query(ge=-180, le=180, description="Pin longitude.")],
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> GeoReverseResponse:
    """Signed-in only (Q-GEO-2). Only the rounded pin point and the language reach the provider
    (BRQ-14 R7); the client never sends the device location (R8)."""
    return GeoReverseResponse.from_dto(await use_case.execute(lat=lat, lng=lng))
