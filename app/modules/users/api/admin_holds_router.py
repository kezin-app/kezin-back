from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, status

from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.core.authentication import require_staff_roles
from app.modules.users.api.dependencies import (
    CreateLegalHoldUseCaseDep,
    ReleaseLegalHoldUseCaseDep,
)
from app.modules.users.api.schemas import (
    AdminLegalHoldCreateRequest,
    AdminLegalHoldResponse,
    AdminReasonRequest,
)

router = APIRouter(prefix="/admin/users", tags=["admin_users"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
HoldStaffDep = Annotated[
    StaffPrincipal,
    Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR)),
]


@router.post(
    "/{user_id}/legal-holds",
    operation_id="admin_users_create_legal_hold",
    response_model=AdminLegalHoldResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Place a legal hold on a user's data.",
)
async def admin_users_create_legal_hold(
    user_id: UUID,
    body: AdminLegalHoldCreateRequest,
    staff: HoldStaffDep,
    use_case: CreateLegalHoldUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminLegalHoldResponse:
    """Roles: super_admin, admin, moderator. Keeps the related data out of erasure while a
    complaint or an authority matter is open (BRQ-13 A11); a running deletion moves to
    `partially_held` for the held scope."""
    hold = await use_case.execute(staff, user_id, body.reason, body.case_id)
    return AdminLegalHoldResponse.from_dto(hold)


@router.post(
    "/{user_id}/legal-holds/{hold_id}/release",
    operation_id="admin_users_release_legal_hold",
    response_model=AdminLegalHoldResponse,
    summary="Release a legal hold.",
)
async def admin_users_release_legal_hold(
    user_id: UUID,
    hold_id: UUID,
    body: AdminReasonRequest,
    staff: HoldStaffDep,
    use_case: ReleaseLegalHoldUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminLegalHoldResponse:
    """Roles: super_admin, admin, moderator. Ends the hold with a reason; a `partially_held`
    deletion resumes erasure of the released scope on its next run."""
    hold = await use_case.execute(staff, user_id, hold_id, body.reason)
    return AdminLegalHoldResponse.from_dto(hold)
