from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query, status

from app.common.admin.paging import admin_paging
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.pagination.schemas import PaginationParams
from app.core.authentication import require_staff_roles
from app.modules.places.api.dependencies import (
    ArchivePlaceUseCaseDep,
    CreatePlaceUseCaseDep,
    GetAdminPlaceUseCaseDep,
    ListAdminPlacesUseCaseDep,
    RestorePlaceUseCaseDep,
    UpdatePlaceUseCaseDep,
)
from app.modules.places.api.schemas import (
    AdminPlaceKind,
    AdminPlacePageResponse,
    AdminPlaceReasonRequest,
    AdminPlaceResponse,
    AdminPlaceState,
    AdminPlaceUpdateRequest,
    AdminPlaceUpsertRequest,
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
PlaceWriterDep = Annotated[
    StaffPrincipal,
    Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR)),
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


@router.post(
    "",
    operation_id="admin_places_create_place",
    response_model=AdminPlaceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a place to the catalog.",
)
async def admin_places_create_place(
    body: AdminPlaceUpsertRequest,
    staff: PlaceWriterDep,
    use_case: CreatePlaceUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminPlaceResponse:
    """Photos must be `place_photo` media uploaded through `admin_media_create_upload`.
    `checked_at` = today (Asia/Almaty). Venues need opening hours; nature places need access
    rules. The district is derived from the point when left empty (Decision Q-DISTRICT).
    Roles: super_admin, admin, moderator."""
    return AdminPlaceResponse.from_dto(await use_case.execute(staff, body.to_command()))


@router.put(
    "/{place_id}",
    operation_id="admin_places_update_place",
    response_model=AdminPlaceResponse,
    summary="Replace the curated fields of a place.",
)
async def admin_places_update_place(
    place_id: Annotated[UUID, Path()],
    body: AdminPlaceUpdateRequest,
    staff: PlaceWriterDep,
    use_case: UpdatePlaceUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminPlaceResponse:
    """Full replacement. `checked_at` becomes today when hours, exceptions or access rules
    change, or when `confirm_checked` is true (Decision D-13). Emits `places.place.updated`
    with `hours_changed`; existing events keep their address (BRQ-04 A20). A save against an
    outdated `expected_updated_at` is PLACE_CHANGED and writes nothing (D-39).
    Roles: super_admin, admin, moderator."""
    return AdminPlaceResponse.from_dto(
        await use_case.execute(staff, place_id, body.to_command(), body.expected_updated_at)
    )


@router.post(
    "/{place_id}/archive",
    operation_id="admin_places_archive_place",
    response_model=AdminPlaceResponse,
    summary="Archive a place (remove it from the picker).",
)
async def admin_places_archive_place(
    place_id: Annotated[UUID, Path()],
    body: AdminPlaceReasonRequest,
    staff: PlaceWriterDep,
    use_case: ArchivePlaceUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminPlaceResponse:
    """The place disappears from `places_list_places`; existing events keep their address and
    place card (BRQ-04 A20). Emits `places.place.archived`. Roles: super_admin, admin,
    moderator."""
    return AdminPlaceResponse.from_dto(await use_case.execute(staff, place_id, body.reason))


@router.post(
    "/{place_id}/restore",
    operation_id="admin_places_restore_place",
    response_model=AdminPlaceResponse,
    summary="Return an archived place to the picker.",
)
async def admin_places_restore_place(
    place_id: Annotated[UUID, Path()],
    body: AdminPlaceReasonRequest,
    staff: PlaceWriterDep,
    use_case: RestorePlaceUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminPlaceResponse:
    """archived -> active (Decision D-13). Emits `places.place.updated`. Roles: super_admin,
    admin, moderator."""
    return AdminPlaceResponse.from_dto(await use_case.execute(staff, place_id, body.reason))
