from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.common.pagination.schemas import SortingMethod
from app.modules.geo.api.dependencies import SearchAddressesUseCaseDep, admin_geo_rate_limit
from app.modules.geo.api.schemas import GeoAddressResultPageResponse

router = APIRouter(
    prefix="/admin/geo", tags=["admin_geo"], dependencies=[Depends(admin_geo_rate_limit)]
)

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]


@router.get(
    "/search",
    operation_id="admin_geo_search_addresses",
    response_model=GeoAddressResultPageResponse,
    summary="Search addresses for a catalog place.",
)
async def admin_geo_search_addresses(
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
    accept_language: AcceptLanguageHeader = None,
) -> GeoAddressResultPageResponse:
    """The map point of a place (BRQ-13 S6; roles checked by the router dependency). Only the
    text, the language and the city bbox reach the provider, never a staff id (BRQ-14 R7)."""
    result = await use_case.execute(
        text=q,
        city_id=city_id,
        page_number=page_number,
        limit=limit,
        sort_key=sort_key,
    )
    return GeoAddressResultPageResponse.from_dto(result)
