from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, status

from app.common.admin.paging import admin_paging
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.pagination.schemas import PaginationParams
from app.core.authentication import require_staff_roles
from app.modules.users.api.dependencies import (
    ChangeStaffRoleUseCaseDep,
    CreateStaffAccountUseCaseDep,
    DisableStaffAccountUseCaseDep,
    EnableStaffAccountUseCaseDep,
    ListStaffAccountsUseCaseDep,
    ReissueStaffSetupLinkUseCaseDep,
    RevokeStaffSessionsUseCaseDep,
)
from app.modules.users.api.schemas import (
    AdminReasonRequest,
    AdminStaffAccount,
    AdminStaffAccountCreatedResponse,
    AdminStaffAccountCreateRequest,
    AdminStaffAccountPageResponse,
    AdminStaffRoleChangeRequest,
    AdminStaffSessionRevocationResponse,
    AdminStaffSetupLinkResponse,
    admin_staff_account_page_response,
)
from app.modules.users.domain.enums import UserRole

router = APIRouter(prefix="/admin/staff-accounts", tags=["admin_users"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
SuperAdminDep = Annotated[StaffPrincipal, Depends(require_staff_roles(StaffRole.SUPER_ADMIN))]


@router.get(
    "",
    operation_id="admin_users_list_staff_accounts",
    response_model=AdminStaffAccountPageResponse,
    summary="List staff accounts.",
)
async def admin_users_list_staff_accounts(
    staff: SuperAdminDep,
    use_case: ListStaffAccountsUseCaseDep,
    params: Annotated[PaginationParams, Depends(admin_paging("created_at"))],
    accept_language: AcceptLanguageHeader = None,
) -> AdminStaffAccountPageResponse:
    """Roles: super_admin. Staff rows (role is not `user`) with role, account state and last
    sign-in (BRQ-13 4.7 staffAccount). Sort keys: `created_at` (default), `role`,
    `last_sign_in_at`."""
    page = await use_case.execute(
        offset=(params.page_number - 1) * params.limit,
        limit=params.limit,
        sort_key=params.sort_key,
        sorting_method=params.sorting_method,
    )
    return admin_staff_account_page_response(page, params)


@router.post(
    "",
    operation_id="admin_users_create_staff_account",
    response_model=AdminStaffAccountCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a staff account and its one-time setup link.",
)
async def admin_users_create_staff_account(
    body: AdminStaffAccountCreateRequest,
    staff: SuperAdminDep,
    use_case: CreateStaffAccountUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminStaffAccountCreatedResponse:
    """Roles: super_admin. The setup link (72 h) is returned once and never stored in clear;
    the new member sets a password and signs in with e-mail and password (no MFA, D-32).
    `is_emergency` marks the emergency admin account of A17 (role super_admin only)."""
    result = await use_case.execute(
        staff,
        email=body.email,
        display_name=body.display_name,
        role=UserRole(body.role),
        is_emergency=body.is_emergency,
    )
    return AdminStaffAccountCreatedResponse.from_dto(result)


@router.post(
    "/{user_id}/disable",
    operation_id="admin_users_disable_staff_account",
    response_model=AdminStaffAccount,
    summary="Disable a staff account.",
)
async def admin_users_disable_staff_account(
    user_id: UUID,
    body: AdminReasonRequest,
    staff: SuperAdminDep,
    use_case: DisableStaffAccountUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminStaffAccount:
    """Roles: super_admin. Disables sign-in and revokes every staff session; self-disable and
    disabling the last super_admin are refused."""
    return AdminStaffAccount.from_dto(await use_case.execute(staff, user_id, body.reason))


@router.post(
    "/{user_id}/enable",
    operation_id="admin_users_enable_staff_account",
    response_model=AdminStaffAccount,
    summary="Re-enable a disabled staff account.",
)
async def admin_users_enable_staff_account(
    user_id: UUID,
    body: AdminReasonRequest,
    staff: SuperAdminDep,
    use_case: EnableStaffAccountUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminStaffAccount:
    """Roles: super_admin. Allows sign-in again with the current password."""
    return AdminStaffAccount.from_dto(await use_case.execute(staff, user_id, body.reason))


@router.put(
    "/{user_id}/role",
    operation_id="admin_users_change_staff_role",
    response_model=AdminStaffAccount,
    summary="Change the role of a staff account.",
)
async def admin_users_change_staff_role(
    user_id: UUID,
    body: AdminStaffRoleChangeRequest,
    staff: SuperAdminDep,
    use_case: ChangeStaffRoleUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminStaffAccount:
    """Roles: super_admin. Bumps `authorization_version`, which invalidates issued access
    tokens. A super_admin cannot change their own role; the last active super_admin cannot be
    demoted."""
    return AdminStaffAccount.from_dto(
        await use_case.execute(staff, user_id, UserRole(body.role), body.reason)
    )


@router.post(
    "/{user_id}/session-revocation",
    operation_id="admin_users_revoke_staff_sessions",
    response_model=AdminStaffSessionRevocationResponse,
    summary="Sign a staff member out everywhere.",
)
async def admin_users_revoke_staff_sessions(
    user_id: UUID,
    body: AdminReasonRequest,
    staff: SuperAdminDep,
    use_case: RevokeStaffSessionsUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminStaffSessionRevocationResponse:
    """Roles: super_admin."""
    revoked = await use_case.execute(staff, user_id, body.reason)
    return AdminStaffSessionRevocationResponse(revoked_sessions=revoked)


@router.post(
    "/{user_id}/setup-link",
    operation_id="admin_users_reissue_staff_setup_link",
    response_model=AdminStaffSetupLinkResponse,
    summary="Issue a new password setup link to a staff member.",
)
async def admin_users_reissue_staff_setup_link(
    user_id: UUID,
    body: AdminReasonRequest,
    staff: SuperAdminDep,
    use_case: ReissueStaffSetupLinkUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminStaffSetupLinkResponse:
    """Roles: super_admin. The current password stops working, earlier links and the lock are
    voided and every session is revoked (Decision D-33). The link (72 h) is returned once; the
    response is not stored for replay."""
    result = await use_case.execute(staff, user_id, body.reason)
    return AdminStaffSetupLinkResponse.from_dto(result)
