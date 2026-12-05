from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query, status

from app.common.admin.paging import admin_paging
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.pagination.schemas import PaginationParams
from app.core.authentication import require_staff_roles
from app.modules.reports.api.dependencies import (
    CreateAdminActionUseCaseDep,
    GetAdminActionUseCaseDep,
    ListAdminActionsUseCaseDep,
)
from app.modules.reports.api.schemas import (
    AdminReportActionCreateRequest,
    AdminReportActionPageResponse,
    AdminReportActionResponse,
    AdminReportActionStatus,
    AdminReportActionTargetType,
    AdminReportActionType,
    admin_report_action_page_response,
)
from app.modules.reports.domain.entities import AdminActionFilter
from app.modules.reports.domain.enums import ActionType, TargetType

router = APIRouter(prefix="/admin/reports", tags=["admin_reports"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
ActionReaderDep = Annotated[
    StaffPrincipal,
    Depends(
        require_staff_roles(
            StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR, StaffRole.SUPPORT
        )
    ),
]
ActionWriterDep = Annotated[
    StaffPrincipal,
    Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR)),
]


@router.get(
    "/actions",
    operation_id="admin_reports_list_actions",
    response_model=AdminReportActionPageResponse,
    summary="Moderation history (actions by subject, case or target).",
)
async def admin_reports_list_actions(
    staff: ActionReaderDep,
    use_case: ListAdminActionsUseCaseDep,
    params: Annotated[PaginationParams, Depends(admin_paging("created_at"))],
    subject_user_id: Annotated[UUID | None, Query()] = None,
    case_id: Annotated[UUID | None, Query()] = None,
    target_type: Annotated[AdminReportActionTargetType | None, Query()] = None,
    target_id: Annotated[UUID | None, Query()] = None,
    action_type: Annotated[AdminReportActionType | None, Query()] = None,
    status: Annotated[AdminReportActionStatus | None, Query()] = None,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportActionPageResponse:
    """The immutable action log (S3 step 2, S9 step 2, R5). Roles: super_admin, admin,
    moderator, support (read-only). Sort keys: `created_at` (default)."""
    page = await use_case.execute(
        AdminActionFilter(
            subject_user_id=subject_user_id,
            case_id=case_id,
            target_type=None if target_type is None else TargetType(target_type.value),
            target_id=target_id,
            action_type=None if action_type is None else ActionType(action_type.value),
            status=None if status is None else status.value,
        ),
        offset=(params.page_number - 1) * params.limit,
        limit=params.limit,
        sort_key=params.sort_key,
        sorting_method=params.sorting_method,
    )
    return admin_report_action_page_response(page, params)


@router.post(
    "/actions",
    operation_id="admin_reports_create_action",
    response_model=AdminReportActionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Apply a moderation action.",
)
async def admin_reports_create_action(
    body: AdminReportActionCreateRequest,
    staff: ActionWriterDep,
    use_case: CreateAdminActionUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportActionResponse:
    """The effect reaches the owner modules through `reports.moderation_action.applied` (or
    `reverted`) in the same transaction; a non-S1 ban is scheduled after a 24-hour cooling
    period. Roles: super_admin, admin, moderator."""
    return AdminReportActionResponse.from_dto(await use_case.execute(staff, body.to_command()))


@router.get(
    "/actions/{moderation_action_id}",
    operation_id="admin_reports_get_action",
    response_model=AdminReportActionResponse,
    summary="One moderation action with its derived status.",
)
async def admin_reports_get_action(
    moderation_action_id: Annotated[UUID, Path()],
    staff: ActionReaderDep,
    use_case: GetAdminActionUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportActionResponse:
    """Read-only: actions have no edit or delete operation (R6, AC6). Roles: super_admin,
    admin, moderator, support (read-only)."""
    return AdminReportActionResponse.from_dto(await use_case.execute(moderation_action_id))
