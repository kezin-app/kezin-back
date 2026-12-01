from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.common.admin.paging import admin_paging
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.localization.service import get_locale
from app.common.pagination.schemas import PaginationParams
from app.core.authentication import CurrentStaffDep, require_staff_roles
from app.modules.users.api.dependencies import (
    GetAdminUserUseCaseDep,
    ListAdminUsersUseCaseDep,
    SetCommercialBadgeUseCaseDep,
)
from app.modules.users.api.schemas import (
    AdminAccountStatus,
    AdminUserAccessReason,
    AdminUserCommercialBadgeRequest,
    AdminUserCommercialBadgeResponse,
    AdminUserPageResponse,
    AdminUserProfileBasicView,
    AdminUserProfileCaseLinkedView,
    AdminUserProfileFullView,
    AdminUserProfileResponse,
    AdminUserRoleKind,
    AdminUserSearchBy,
    admin_user_page_response,
    admin_user_profile_response,
)
from app.modules.users.application.dto import AdminUserSearchQuery
from app.modules.users.domain.enums import UserStatus

router = APIRouter(prefix="/admin/users", tags=["admin_users"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]


@router.get(
    "",
    operation_id="admin_users_list_users",
    response_model=AdminUserPageResponse,
    summary="Search users by phone, display name, user ID or event ID.",
)
async def admin_users_list_users(
    staff: CurrentStaffDep,
    use_case: ListAdminUsersUseCaseDep,
    params: Annotated[PaginationParams, Depends(admin_paging("created_at"))],
    q: Annotated[
        str | None,
        Query(
            min_length=1,
            max_length=100,
            description="Phone (E.164), display name, user id or event id.",
        ),
    ] = None,
    search_by: AdminUserSearchBy = "auto",
    status: Annotated[list[AdminAccountStatus] | None, Query()] = None,
    role_kind: AdminUserRoleKind = "user",
    accept_language: AcceptLanguageHeader = None,
) -> AdminUserPageResponse:
    """Roles: super_admin, admin, moderator, support (`role_kind=staff`: super_admin only).
    A search by phone is access-logged with the masked number (Decision D-11)."""
    page = await use_case.execute(
        staff,
        AdminUserSearchQuery(
            query=q,
            search_by=search_by,
            statuses=tuple(UserStatus(value) for value in status or ()),
            staff=role_kind == "staff",
            offset=(params.page_number - 1) * params.limit,
            limit=params.limit,
            sort_key=params.sort_key,
            sorting_method=params.sorting_method,
        ),
    )
    return admin_user_page_response(page, params)


@router.get(
    "/{user_id}",
    operation_id="admin_users_get_user",
    response_model=AdminUserProfileResponse,
    summary="Open the staff profile of a user (access-logged).",
)
async def admin_users_get_user(
    user_id: UUID,
    access_reason: Annotated[AdminUserAccessReason, Query()],
    staff: CurrentStaffDep,
    use_case: GetAdminUserUseCaseDep,
    case_id: Annotated[
        UUID | None, Query(description="Reports case linking the moderator to this user.")
    ] = None,
    accept_language: AcceptLanguageHeader = None,
) -> AdminUserProfileFullView | AdminUserProfileCaseLinkedView | AdminUserProfileBasicView:
    """Roles: super_admin, admin, moderator, support. The view depends on the role and the case
    link (BRQ-13 R7, AC8); every call writes an access entry."""
    profile = await use_case.execute(
        staff,
        user_id,
        access_reason=access_reason,
        case_id=case_id,
        language=get_locale(),
    )
    return admin_user_profile_response(profile)


BadgeStaffDep = Annotated[
    StaffPrincipal,
    Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR)),
]


@router.put(
    "/{user_id}/commercial-badge",
    operation_id="admin_users_set_commercial_badge",
    response_model=AdminUserCommercialBadgeResponse,
    summary="Set or clear the Commercial badge as a moderator.",
)
async def admin_users_set_commercial_badge(
    user_id: UUID,
    body: AdminUserCommercialBadgeRequest,
    staff: BadgeStaffDep,
    use_case: SetCommercialBadgeUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminUserCommercialBadgeResponse:
    """Roles: super_admin, admin, moderator. Sets `is_commercial` with
    `commercial_set_by = moderator`; the user cannot turn it off (COMMERCIAL_SET_BY_MODERATOR).
    Emits `users.user.commercial_changed`; audited with the reason."""
    result = await use_case.execute(staff, user_id, body.is_commercial, body.reason)
    return AdminUserCommercialBadgeResponse.from_dto(result)
