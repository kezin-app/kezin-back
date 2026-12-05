from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path

from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.core.authentication import require_staff_roles
from app.modules.reports.api.dependencies import (
    GetInvitationFileUseCaseDep,
    ResolveInvitationFileUseCaseDep,
)
from app.modules.reports.api.schemas import (
    AdminReportInvitationFileResolveRequest,
    AdminReportInvitationFileResponse,
)

router = APIRouter(prefix="/admin/reports", tags=["admin_reports"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
FileReaderDep = Annotated[
    StaffPrincipal,
    Depends(
        require_staff_roles(
            StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR, StaffRole.SUPPORT
        )
    ),
]
FileWriterDep = Annotated[
    StaffPrincipal,
    Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR)),
]
GroupIdPath = Annotated[UUID, Path()]


@router.get(
    "/invitation-files/{group_id}",
    operation_id="admin_reports_get_invitation_file",
    response_model=AdminReportInvitationFileResponse,
    summary="Open an invitation-report file of one sender.",
)
async def admin_reports_get_invitation_file(
    group_id: GroupIdPath,
    staff: FileReaderDep,
    use_case: GetInvitationFileUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportInvitationFileResponse:
    """The sender, the sender's invitation history and earlier restrictions, and every report
    with its own legal deadline (S9 step 2). Access-logged. Roles: super_admin, admin,
    moderator, support (read-only)."""
    return AdminReportInvitationFileResponse.from_dto(await use_case.execute(staff, group_id))


@router.post(
    "/invitation-files/{group_id}/resolution",
    operation_id="admin_reports_resolve_invitation_file",
    response_model=AdminReportInvitationFileResponse,
    summary="Decide an invitation file once and reply to every reporter.",
)
async def admin_reports_resolve_invitation_file(
    group_id: GroupIdPath,
    body: AdminReportInvitationFileResolveRequest,
    staff: FileWriterDep,
    use_case: ResolveInvitationFileUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportInvitationFileResponse:
    """One decision for the file; a warning or cooldown writes one action and the sender gets
    N11 without reporters or invitations; an active automatic cooldown is confirmed without a
    second action (A25). Every reporter gets the template reply. Roles: super_admin, admin,
    moderator."""
    return AdminReportInvitationFileResponse.from_dto(
        await use_case.execute(staff, group_id, body.to_command())
    )
