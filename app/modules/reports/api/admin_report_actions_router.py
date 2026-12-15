from typing import Annotated, Literal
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
    ListAdminAutomatedDecisionsUseCaseDep,
    ResolveAgeCheckUseCaseDep,
)
from app.modules.reports.api.schemas import (
    AdminReportActionCreateRequest,
    AdminReportActionPageResponse,
    AdminReportActionResponse,
    AdminReportActionStatus,
    AdminReportActionTargetType,
    AdminReportActionType,
    AdminReportAgeCheckRequest,
    AdminReportAutomatedDecisionPageResponse,
    admin_report_action_page_response,
    admin_report_automated_decision_page_response,
)
from app.modules.reports.domain.entities import AdminActionFilter, AdminAutomatedDecisionFilter
from app.modules.reports.domain.enums import ActionType, AutomatedDecisionStatus, TargetType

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
    period. A ban on a case takes the severity set at triage and is refused without one
    (ADMIN_REPORT_TRIAGE_REQUIRED). Roles: super_admin, admin, moderator."""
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


@router.post(
    "/actions/{moderation_action_id}/age-check",
    operation_id="admin_reports_resolve_age_check",
    response_model=AdminReportActionResponse,
    summary="Resolve the age check of a suspected-minor suspension.",
)
async def admin_reports_resolve_age_check(
    moderation_action_id: Annotated[UUID, Path()],
    body: AdminReportAgeCheckRequest,
    staff: ActionWriterDep,
    use_case: ResolveAgeCheckUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportActionResponse:
    """`refuted` (the person proved 18+) writes a `restore` reverting the suspension;
    `confirmed_minor` ends the check and users deletes the account (`under_age`). Without a
    decision the job expires the check at 7 days (A7). Roles: super_admin, admin, moderator."""
    return AdminReportActionResponse.from_dto(
        await use_case.execute(staff, moderation_action_id, body.to_command())
    )


@router.get(
    "/automated-decisions",
    operation_id="admin_reports_list_automated_decisions",
    response_model=AdminReportAutomatedDecisionPageResponse,
    summary="Automated decisions of a user (Approval-only joining, invitation cooldown, auto-hide).",
)
async def admin_reports_list_automated_decisions(
    staff: ActionReaderDep,
    use_case: ListAdminAutomatedDecisionsUseCaseDep,
    params: Annotated[PaginationParams, Depends(admin_paging("applied_at"))],
    user_id: Annotated[UUID | None, Query()] = None,
    status: Annotated[Literal["applied", "lifted"] | None, Query()] = None,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportAutomatedDecisionPageResponse:
    """Lifting one is `admin_reports_create_action` with `lift_automated_decision`. Roles:
    super_admin, admin, moderator, support (read-only). Sort keys: `applied_at` (default)."""
    page = await use_case.execute(
        AdminAutomatedDecisionFilter(
            user_id=user_id,
            status=None if status is None else AutomatedDecisionStatus(status),
        ),
        offset=(params.page_number - 1) * params.limit,
        limit=params.limit,
        sort_key=params.sort_key,
        sorting_method=params.sorting_method,
    )
    return admin_report_automated_decision_page_response(page, params)
