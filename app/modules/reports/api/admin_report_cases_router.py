from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, status

from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.core.authentication import require_staff_roles
from app.modules.reports.api.dependencies import (
    AssignAdminCaseUseCaseDep,
    DecideAdminAppealUseCaseDep,
    GetAdminCaseUseCaseDep,
    ListAssignableStaffUseCaseDep,
    RecordPoliceReportUseCaseDep,
    RegisterAdminCaseUseCaseDep,
    ReplyToAdminCaseUseCaseDep,
    TriageAdminCaseUseCaseDep,
)
from app.modules.reports.api.schemas import (
    AdminAssignableStaffListResponse,
    AdminReportAppealDecisionRequest,
    AdminReportAssignRequest,
    AdminReportCaseRegisteredResponse,
    AdminReportCaseRegisterRequest,
    AdminReportCaseResponse,
    AdminReportPoliceReport,
    AdminReportPoliceReportRequest,
    AdminReportReplyRequest,
    AdminReportTriageRequest,
)
from app.modules.reports.domain.enums import Severity

router = APIRouter(prefix="/admin/reports", tags=["admin_reports"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
CaseReaderDep = Annotated[
    StaffPrincipal,
    Depends(
        require_staff_roles(
            StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR, StaffRole.SUPPORT
        )
    ),
]
CaseWriterDep = Annotated[
    StaffPrincipal,
    Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR)),
]
CaseIdPath = Annotated[UUID, Path()]


@router.post(
    "/cases",
    operation_id="admin_reports_register_case",
    response_model=AdminReportCaseRegisteredResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a guest e-mail complaint or a staff-initiated case.",
)
async def admin_reports_register_case(
    body: AdminReportCaseRegisterRequest,
    staff: CaseWriterDep,
    use_case: RegisterAdminCaseUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportCaseRegisteredResponse:
    """`guest_complaint`: an e-mail complaint; the 20-day legal deadline counts from
    `received_at` (Decision Q-ADMIN-REPORTS-1). `staff_report`: a case staff open themselves
    (e.g. a suspected minor) so the following action has a case; no reporter reply (D-21).
    Roles: super_admin, admin, moderator."""
    return AdminReportCaseRegisteredResponse.from_dto(
        await use_case.execute(staff, body.to_command())
    )


@router.get(
    "/cases/{case_id}",
    operation_id="admin_reports_get_case",
    response_model=AdminReportCaseResponse,
    summary="Open a case with its target snapshot, evidence and history (access-logged).",
)
async def admin_reports_get_case(
    case_id: CaseIdPath,
    staff: CaseReaderDep,
    use_case: GetAdminCaseUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportCaseResponse:
    """Opening it writes an access entry (R7). Roles: super_admin, admin, moderator, support
    (read-only)."""
    return AdminReportCaseResponse.from_dto(await use_case.execute(staff, case_id))


@router.post(
    "/cases/{case_id}/triage",
    operation_id="admin_reports_triage_case",
    response_model=AdminReportCaseResponse,
    summary="Set the severity S1–S4 at triage.",
)
async def admin_reports_triage_case(
    case_id: CaseIdPath,
    body: AdminReportTriageRequest,
    staff: CaseWriterDep,
    use_case: TriageAdminCaseUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportCaseResponse:
    """Moves `received` → `triaged` (or changes the severity) and recomputes the target
    deadline; the legal deadline never changes. Roles: super_admin, admin, moderator."""
    return AdminReportCaseResponse.from_dto(
        await use_case.execute(staff, case_id, Severity(body.severity.value), body.note)
    )


@router.put(
    "/cases/{case_id}/assignee",
    operation_id="admin_reports_assign_case",
    response_model=AdminReportCaseResponse,
    summary="Assign or unassign a case (or its whole group).",
)
async def admin_reports_assign_case(
    case_id: CaseIdPath,
    body: AdminReportAssignRequest,
    staff: CaseWriterDep,
    use_case: AssignAdminCaseUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportCaseResponse:
    """Null unassigns; every open member case of the group gets the same assignee.
    Roles: super_admin, admin, moderator."""
    return AdminReportCaseResponse.from_dto(
        await use_case.execute(staff, case_id, body.assignee_staff_id)
    )


@router.get(
    "/assignable-staff",
    operation_id="admin_reports_list_assignable_staff",
    response_model=AdminAssignableStaffListResponse,
    summary="Staff a case can be assigned to.",
)
async def admin_reports_list_assignable_staff(
    staff: CaseWriterDep,
    use_case: ListAssignableStaffUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAssignableStaffListResponse:
    """The enabled staff accounts with role moderator, admin or super_admin: exactly the set
    `admin_reports_assign_case` accepts as assignee. Sorted by display name; not paginated.
    Roles: super_admin, admin, moderator."""
    return AdminAssignableStaffListResponse.from_dtos(await use_case.execute())


@router.post(
    "/cases/{case_id}/reply",
    operation_id="admin_reports_reply_to_case",
    response_model=AdminReportCaseResponse,
    summary="Send the reasoned reply and close the decision.",
)
async def admin_reports_reply_to_case(
    case_id: CaseIdPath,
    body: AdminReportReplyRequest,
    staff: CaseWriterDep,
    use_case: ReplyToAdminCaseUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportCaseResponse:
    """Reports and guest complaints: the case moves through `decided` to `answered` with a
    14-day appeal window and the reporter is told (N10; guests by e-mail). `apply_to_group`
    sends the same reply to every open member case. Roles: super_admin, admin, moderator."""
    return AdminReportCaseResponse.from_dto(
        await use_case.execute(staff, case_id, body.to_command())
    )


@router.post(
    "/cases/{case_id}/appeal-decision",
    operation_id="admin_reports_decide_appeal",
    response_model=AdminReportCaseResponse,
    summary="Decide an appeal or an objection to an automated decision.",
)
async def admin_reports_decide_appeal(
    case_id: CaseIdPath,
    body: AdminReportAppealDecisionRequest,
    staff: CaseWriterDep,
    use_case: DecideAdminAppealUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportCaseResponse:
    """`upheld` reverts the appealed subject in the same transaction, `rejected` keeps it; the
    reply is sent and the appeal closes (`replied_final`). The reviewer's own decision, of any
    severity, waits 24 hours after the appeal (`details.retry_at`). Roles: super_admin, admin,
    moderator."""
    return AdminReportCaseResponse.from_dto(
        await use_case.execute(staff, case_id, body.to_command())
    )


@router.post(
    "/cases/{case_id}/police-reports",
    operation_id="admin_reports_record_police_report",
    response_model=AdminReportPoliceReport,
    status_code=status.HTTP_201_CREATED,
    summary="Record that a case was reported to the police.",
)
async def admin_reports_record_police_report(
    case_id: CaseIdPath,
    body: AdminReportPoliceReportRequest,
    staff: CaseWriterDep,
    use_case: RecordPoliceReportUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportPoliceReport:
    """The report is made outside Kezin; this records its reference and time. Immutable once
    saved (BRQ-11 R5). Roles: super_admin, admin, moderator."""
    return AdminReportPoliceReport.from_dto(
        await use_case.execute(staff, case_id, body.to_command())
    )
