from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.common.admin.paging import admin_paging
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.core.authentication import require_staff_roles
from app.modules.reports.api.dependencies import (
    ListAdminCasesUseCaseDep,
    ListAdminQueueUseCaseDep,
    ListAdminReplyTemplatesUseCaseDep,
)
from app.modules.reports.api.schemas import (
    TEMPLATE_PURPOSE_TO_STORED,
    AdminReportCaseKind,
    AdminReportCasePageResponse,
    AdminReportCaseStatus,
    AdminReportQueueItemKind,
    AdminReportQueueItemPageResponse,
    AdminReportReplyTemplatePageResponse,
    AdminReportSeverity,
    AdminReportTargetType,
    AdminReportTemplatePurpose,
    admin_report_case_page_response,
    admin_report_queue_page_response,
    admin_report_reply_template_page_response,
)
from app.modules.reports.domain.entities import AdminCaseFilter, AdminQueueFilter
from app.modules.reports.domain.enums import (
    CaseKind,
    CaseStatus,
    QueueItemKind,
    Severity,
    TargetType,
)

_ASC = SortingMethod.ASC

router = APIRouter(prefix="/admin/reports", tags=["admin_reports"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
ReaderDep = Annotated[
    StaffPrincipal,
    Depends(
        require_staff_roles(
            StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR, StaffRole.SUPPORT
        )
    ),
]


@router.get(
    "/queue",
    operation_id="admin_reports_list_queue",
    response_model=AdminReportQueueItemPageResponse,
    summary="The moderation queue, nearest legal deadline first.",
)
async def admin_reports_list_queue(
    staff: ReaderDep,
    use_case: ListAdminQueueUseCaseDep,
    params: Annotated[PaginationParams, Depends(admin_paging("created_at"))],
    item_kind: Annotated[AdminReportQueueItemKind | None, Query()] = None,
    case_kind: Annotated[list[AdminReportCaseKind] | None, Query()] = None,
    severity: Annotated[list[AdminReportSeverity] | None, Query()] = None,
    status: Annotated[list[AdminReportCaseStatus] | None, Query()] = None,
    assignee_staff_id: Annotated[UUID | None, Query()] = None,
    unassigned: Annotated[bool | None, Query()] = None,
    overdue_only: Annotated[bool | None, Query()] = None,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportQueueItemPageResponse:
    """Roles: super_admin, admin, moderator, support (read-only). Sort keys: `legal_due_at`,
    `target_due_at`, `created_at` (default), `severity`."""
    page = await use_case.execute(
        AdminQueueFilter(
            item_kind=None if item_kind is None else QueueItemKind(item_kind.value),
            case_kinds=tuple(CaseKind(kind.value) for kind in case_kind or ()),
            severities=tuple(Severity(item.value) for item in severity or ()),
            statuses=tuple(CaseStatus(item.value) for item in status or ()),
            assignee_staff_id=assignee_staff_id,
            unassigned=bool(unassigned),
            overdue_only=bool(overdue_only),
        ),
        offset=(params.page_number - 1) * params.limit,
        limit=params.limit,
        sort_key=params.sort_key,
        sorting_method=params.sorting_method,
    )
    return admin_report_queue_page_response(page, params)


@router.get(
    "/cases",
    operation_id="admin_reports_list_cases",
    response_model=AdminReportCasePageResponse,
    summary="Search cases (reports by and against a user, cases on a target).",
)
async def admin_reports_list_cases(
    staff: ReaderDep,
    use_case: ListAdminCasesUseCaseDep,
    params: Annotated[PaginationParams, Depends(admin_paging("created_at"))],
    case_number: Annotated[str | None, Query(pattern=r"^KZ-\d{4}-\d{6}$")] = None,
    reporter_user_id: Annotated[UUID | None, Query()] = None,
    target_owner_user_id: Annotated[UUID | None, Query()] = None,
    target_type: Annotated[AdminReportTargetType | None, Query()] = None,
    target_id: Annotated[UUID | None, Query()] = None,
    kind: Annotated[AdminReportCaseKind | None, Query()] = None,
    status: Annotated[AdminReportCaseStatus | None, Query()] = None,
    is_bad_faith: Annotated[bool | None, Query()] = None,
    case_group_id: Annotated[UUID | None, Query()] = None,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportCasePageResponse:
    """Roles: super_admin, admin, moderator, support (read-only). Sort keys: `created_at`
    (default), `due_at`."""
    page = await use_case.execute(
        AdminCaseFilter(
            case_number=case_number,
            reporter_user_id=reporter_user_id,
            target_owner_user_id=target_owner_user_id,
            target_type=None if target_type is None else TargetType(target_type.value),
            target_id=target_id,
            kind=None if kind is None else CaseKind(kind.value),
            status=None if status is None else CaseStatus(status.value),
            is_bad_faith=is_bad_faith,
            case_group_id=case_group_id,
        ),
        offset=(params.page_number - 1) * params.limit,
        limit=params.limit,
        sort_key=params.sort_key,
        sorting_method=params.sorting_method,
    )
    return admin_report_case_page_response(page, params)


@router.get(
    "/reply-templates",
    operation_id="admin_reports_list_reply_templates",
    response_model=AdminReportReplyTemplatePageResponse,
    summary="Reply templates for reporters, appeals and invitation files.",
)
async def admin_reports_list_reply_templates(
    staff: ReaderDep,
    use_case: ListAdminReplyTemplatesUseCaseDep,
    params: Annotated[PaginationParams, Depends(admin_paging("position", _ASC))],
    purpose: Annotated[AdminReportTemplatePurpose | None, Query()] = None,
    case_kind: Annotated[AdminReportCaseKind | None, Query()] = None,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportReplyTemplatePageResponse:
    """Roles: super_admin, admin, moderator, support (read-only). Sort keys: `position`
    (default)."""
    page = await use_case.execute(
        () if purpose is None else TEMPLATE_PURPOSE_TO_STORED[purpose],
        case_kind=None if case_kind is None else CaseKind(case_kind.value),
        offset=(params.page_number - 1) * params.limit,
        limit=params.limit,
        sort_key=params.sort_key,
        sorting_method=params.sorting_method,
    )
    return admin_report_reply_template_page_response(page, params)
