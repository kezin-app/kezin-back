from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query

from app.common.pagination.schemas import build_base_list_request
from app.core.security import guest_rate_limit
from app.modules.places.api.dependencies import (
    ExplicitSortingMethodDep,
    GetPlaceUseCaseDep,
    IsSignedInDep,
    ListPlacesUseCaseDep,
)
from app.modules.places.api.schemas import PlaceCardPageResponse, PlaceDetailResponse, PlaceKind
from app.modules.places.application.dto import GetPlaceQuery, ListPlacesQuery
from app.modules.places.domain.rules.list_sorting import POPULARITY_SORT_KEY

# Both operations are guest-callable and carry the guest rate limit (BRQ-01 R3), counted per IP
# and per `X-Client-Instance`.
router = APIRouter(prefix="/places", tags=["places"], dependencies=[Depends(guest_rate_limit())])

# Guest-callable with an optional token (`security: [{}, UserBearer]`).
OPTIONAL_BEARER: dict[str, Any] = {"security": [{}, {"UserBearer": []}]}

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
    "",
    operation_id="places_list_places",
    response_model=PlaceCardPageResponse,
    summary="List or search popular places",
    openapi_extra=OPTIONAL_BEARER,
)
async def places_list_places(
    use_case: ListPlacesUseCaseDep,
    sorting_method: ExplicitSortingMethodDep,
    page_number: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    sort_key: Annotated[
        str,
        Query(
            min_length=1,
            description=(
                "Column to sort by: `popularity` (default), `distance` or `name`. "
                "Invalid → INVALID_SORT_KEY (422)."
            ),
        ),
    ] = POPULARITY_SORT_KEY,
    city_id: Annotated[
        UUID | None, Query(description="City; the default city when omitted.")
    ] = None,
    kind: Annotated[
        PlaceKind | None, Query(description="Only nature places or only venues.")
    ] = None,
    category_id: Annotated[
        UUID | None, Query(description="Only places that fit this event category.")
    ] = None,
    q: Annotated[
        str | None,
        Query(
            min_length=2,
            max_length=100,
            description="Case-insensitive search by name in any of RU/KK/EN. 2 characters minimum.",
        ),
    ] = None,
    near_lat: Annotated[
        float | None, Query(ge=-90, le=90, description="Approximate latitude for `distance`.")
    ] = None,
    near_lng: Annotated[
        float | None, Query(ge=-180, le=180, description="Approximate longitude for `distance`.")
    ] = None,
    on_date: Annotated[
        date | None,
        Query(description="Event date (Asia/Almaty): fills `hours_on_date` with that day's hours."),
    ] = None,
    start_at: Annotated[
        datetime | None,
        Query(description="Event start: with `end_at`, fills `availability`."),
    ] = None,
    end_at: Annotated[datetime | None, Query(description="Event end.")] = None,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> PlaceCardPageResponse:
    """Active catalog places of a city for the Event Location picker and the "Popular places"
    block. Archived places are never listed. No paid placement: ordering is only by popularity
    among meetups, distance or name (BRQ-04 R13). `near_lat`/`near_lng` are rounded to 2 decimals,
    used only for the distance order and never stored or logged."""
    page = await use_case.execute(
        ListPlacesQuery(
            request=build_base_list_request(
                page_number=page_number,
                limit=limit,
                sorting_method=sorting_method or "desc",
                sort_key=sort_key,
            ),
            sorting_method=sorting_method,
            city_id=city_id,
            kind=kind,
            category_id=category_id,
            q=q,
            near_lat=near_lat,
            near_lng=near_lng,
            on_date=on_date,
            start_at=start_at,
            end_at=end_at,
        )
    )
    return PlaceCardPageResponse.from_dto(page)


@router.get(
    "/{place_id}",
    operation_id="places_get_place",
    response_model=PlaceDetailResponse,
    summary="Get place details",
    openapi_extra=OPTIONAL_BEARER,
)
async def places_get_place(
    place_id: Annotated[UUID, Path(description="Place id.")],
    use_case: GetPlaceUseCaseDep,
    signed_in: IsSignedInDep,
    on_date: Annotated[
        date | None,
        Query(description="Event date (Asia/Almaty): fills `hours_on_date` with that day's hours."),
    ] = None,
    start_at: Annotated[
        datetime | None,
        Query(description="Event start: with `end_at`, fills `availability`."),
    ] = None,
    end_at: Annotated[datetime | None, Query(description="Event end.")] = None,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> PlaceDetailResponse:
    """Full place details for the place page and the place card of an event page. An archived
    place stays readable by id (BRQ-04 A20). `how_to_get` and `tips` are null for a guest."""
    detail = await use_case.execute(
        GetPlaceQuery(
            place_id=place_id,
            on_date=on_date,
            start_at=start_at,
            end_at=end_at,
            is_signed_in=signed_in,
        )
    )
    return PlaceDetailResponse.from_detail(detail)
