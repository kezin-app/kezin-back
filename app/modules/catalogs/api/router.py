from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query

from app.core.security import guest_rate_limit
from app.modules.catalogs.api.dependencies import (
    CatalogListDep,
    DistrictListDep,
    ListCategoriesUseCaseDep,
    ListCitiesUseCaseDep,
    ListDistrictsUseCaseDep,
    ListLanguagesUseCaseDep,
)
from app.modules.catalogs.api.schemas import (
    CatalogCategoryPageResponse,
    CatalogCityPageResponse,
    CatalogDistrictPageResponse,
    CatalogLanguagePageResponse,
)

# Every operation carries the guest rate limit (BRQ-01 R3), counted per IP and per
# `X-Client-Instance`.
router = APIRouter(
    prefix="/catalogs", tags=["catalogs"], dependencies=[Depends(guest_rate_limit())]
)

# Guest-callable with an optional token (`security: [{}, UserBearer]`): no dependency reads the
# `Authorization` header, so a token is accepted and never required or validated; the OpenAPI
# document declares the contract's two alternatives.
OPTIONAL_BEARER: dict[str, Any] = {"security": [{}, {"UserBearer": []}]}

# Contract headers of the catalogs operations; `Accept-Language` is read by the locale middleware.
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
ClientInstanceHeader = Annotated[
    str | None,
    Header(
        alias="X-Client-Instance",
        min_length=16,
        max_length=64,
        description=(
            "Random value generated per app install, used only as a rate-limit key for guests; "
            "never stored with any user data or analytics."
        ),
    ),
]


@router.get(
    "/categories",
    operation_id="catalogs_list_categories",
    response_model=CatalogCategoryPageResponse,
    summary="List event categories (interests)",
    openapi_extra=OPTIONAL_BEARER,
)
async def catalogs_list_categories(
    use_case: ListCategoriesUseCaseDep,
    request: CatalogListDep,
    city_id: Annotated[
        UUID | None,
        Query(description="City for `popularity`; default city when omitted."),
    ] = None,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> CatalogCategoryPageResponse:
    """Active categories; sort keys `position` (default), `popularity` (upcoming Published
    Public Events in `city_id`) and `name`."""
    return CatalogCategoryPageResponse.from_dto(await use_case.execute(request, city_id))


@router.get(
    "/cities",
    operation_id="catalogs_list_cities",
    response_model=CatalogCityPageResponse,
    summary="List cities",
    openapi_extra=OPTIONAL_BEARER,
)
async def catalogs_list_cities(
    use_case: ListCitiesUseCaseDep,
    request: CatalogListDep,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> CatalogCityPageResponse:
    """Active cities with the default flag and map centre; sort keys `position` (default) and
    `name`. Never a boundary, bounding box or state."""
    return CatalogCityPageResponse.from_dto(await use_case.execute(request))


@router.get(
    "/cities/{city_id}/districts",
    operation_id="catalogs_list_districts",
    response_model=CatalogDistrictPageResponse,
    summary="List districts of a city",
    openapi_extra=OPTIONAL_BEARER,
)
async def catalogs_list_districts(
    city_id: Annotated[UUID, Path(description="City id.")],
    use_case: ListDistrictsUseCaseDep,
    request: DistrictListDep,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> CatalogDistrictPageResponse:
    """Active districts of an active city with slug and map centre, never the boundary; sort
    keys `name` (default) and `position`. An unknown or archived city is CITY_NOT_FOUND."""
    return CatalogDistrictPageResponse.from_dto(await use_case.execute(city_id, request))


@router.get(
    "/languages",
    operation_id="catalogs_list_languages",
    response_model=CatalogLanguagePageResponse,
    summary="List event languages",
    openapi_extra=OPTIONAL_BEARER,
)
async def catalogs_list_languages(
    use_case: ListLanguagesUseCaseDep,
    request: CatalogListDep,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> CatalogLanguagePageResponse:
    """Languages an event can be held in, in the order kk, ru, en, other; sort key `position`."""
    return CatalogLanguagePageResponse.from_dto(await use_case.execute(request))
