from typing import Annotated

from fastapi import APIRouter, Depends, Header

from app.common.admin.paging import admin_paging
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.core.authentication import require_staff_roles
from app.modules.users.api.dependencies import ListAccountDeletionsUseCaseDep
from app.modules.users.api.schemas import (
    AdminAccountDeletionPageResponse,
    AdminAccountDeletionStatus,
    admin_account_deletion_page_response,
)
from app.modules.users.domain.enums import DeletionStatus

router = APIRouter(prefix="/admin/account-deletions", tags=["admin_users"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
ReaderDep = Annotated[
    StaffPrincipal,
    Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.SUPPORT)),
]


@router.get(
    "",
    operation_id="admin_users_list_account_deletions",
    response_model=AdminAccountDeletionPageResponse,
    summary="Monitor account deletions against the 15-working-day deadline.",
)
async def admin_users_list_account_deletions(
    staff: ReaderDep,
    use_case: ListAccountDeletionsUseCaseDep,
    params: Annotated[PaginationParams, Depends(admin_paging("due_on", SortingMethod.ASC))],
    status: AdminAccountDeletionStatus | None = None,
    due_soon: bool | None = None,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAccountDeletionPageResponse:
    """Roles: super_admin, admin, support (read-only). Every deletion job with status, due date
    and held scopes; `due_soon` = within 2 working days of `due_on` and not completed (BRQ-13
    R8, 4.6). Sort keys: `due_on` (default), `requested_at`."""
    page = await use_case.execute(
        status=None if status is None else DeletionStatus(status),
        due_soon=due_soon,
        offset=(params.page_number - 1) * params.limit,
        limit=params.limit,
        sort_key=params.sort_key,
        sorting_method=params.sorting_method,
    )
    return admin_account_deletion_page_response(page, params)
