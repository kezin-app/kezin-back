from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query

from app.common.admin.paging import admin_paging
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.pagination.schemas import PaginationParams
from app.core.authentication import require_staff_roles
from app.modules.places.api.dependencies import (
    GetAdminPlaceUseCaseDep,
    ListAdminPlacesUseCaseDep,
)
from app.modules.places.api.schemas import (
    AdminPlaceKind,
    AdminPlacePageResponse,
    AdminPlaceResponse,
    AdminPlaceState,
)
from app.modules.places.application.dto import ListAdminPlacesQuery

router = APIRouter(prefix="/admin/places", tags=["admin_places"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
PlaceReaderDep = Annotated[
    StaffPrincipal,
    Depends(
        require_staff_roles(
            StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR, StaffRole.SUPPORT
        )
    ),
]
PlaceListParams = Annotated[PaginationParams, Depends(admin_paging("name"))]


@router.get(
    "",
    operation_id="admin_places_list_places",
    response_model=AdminPlacePageResponse,
    summary='List catalog places with the "not checked for 90 days" flag.',
)
async def admin_places_list_places(
    _staff: PlaceReaderDep,
    request: PlaceListParams,
    use_case: ListAdminPlacesUseCaseDep,
    q: Annotated[str | None, Query(min_length=1, max_length=120)] = None,
    city_id: UUID | None = None,
    district_id: UUID | None = None,
    category_id: UUID | None = None,
    kind: AdminPlaceKind | None = None,
    state: AdminPlaceState | None = None,
    not_checked_90_days: bool | None = None,
    accept_language: AcceptLanguageHeader = None,
) -> AdminPlacePageResponse:
    """All places, archived included (`state`), with `not_checked_90_days` computed from
    `checked_at` at read time (S6 step 2). Sort keys: `name` (default), `checked_at`,
    `updated_at`. Roles: super_admin, admin, moderator, support (read-only)."""
    page = await use_case.execute(
        ListAdminPlacesQuery(
            request=request,
            q=q,
            city_id=city_id,
            district_id=district_id,
            category_id=category_id,
            kind=kind,
            state=state,
            not_checked_90_days=not_checked_90_days,
        )
    )
    return AdminPlacePageResponse.from_dto(page)


@router.get(
    "/{place_id}",
    operation_id="admin_places_get_place",
    response_model=AdminPlaceResponse,
    summary="One place with every curated field.",
)
async def admin_places_get_place(
    place_id: Annotated[UUID, Path()],
    _staff: PlaceReaderDep,
    use_case: GetAdminPlaceUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminPlaceResponse:
    """Roles: super_admin, admin, moderator, support (read-only)."""
    return AdminPlaceResponse.from_dto(await use_case.execute(place_id))
