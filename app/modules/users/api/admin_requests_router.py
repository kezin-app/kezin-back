from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, status

from app.common.admin.paging import admin_paging
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.pagination.schemas import PaginationParams
from app.core.authentication import require_staff_roles
from app.modules.users.api.dependencies import (
    CreateDataSubjectRequestUseCaseDep,
    ExecuteDataSubjectRequestUseCaseDep,
    ListDataSubjectRequestsUseCaseDep,
    VerifyDataSubjectRequestUseCaseDep,
)
from app.modules.users.api.schemas import (
    AdminDataSubjectRequestCreateRequest,
    AdminDataSubjectRequestPageResponse,
    AdminDataSubjectRequestResponse,
    AdminDataSubjectRequestVerifyRequest,
    admin_data_subject_request_page_response,
)
from app.modules.users.domain.enums import DataSubjectRequestKind, ReceivedVia

router = APIRouter(prefix="/admin/users", tags=["admin_users"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
RunnerDep = Annotated[
    StaffPrincipal, Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN))
]
ReaderDep = Annotated[
    StaffPrincipal,
    Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.SUPPORT)),
]


@router.get(
    "/{user_id}/data-subject-requests",
    operation_id="admin_users_list_data_subject_requests",
    response_model=AdminDataSubjectRequestPageResponse,
    summary="List the data-subject requests (export, deletion) of a user.",
)
async def admin_users_list_data_subject_requests(
    user_id: UUID,
    staff: ReaderDep,
    use_case: ListDataSubjectRequestsUseCaseDep,
    params: Annotated[PaginationParams, Depends(admin_paging("created_at"))],
    accept_language: AcceptLanguageHeader = None,
) -> AdminDataSubjectRequestPageResponse:
    """Roles: super_admin, admin, support (read-only). Sort keys: `created_at` (default),
    `due_on`."""
    page = await use_case.execute(
        user_id,
        offset=(params.page_number - 1) * params.limit,
        limit=params.limit,
        sort_key=params.sort_key,
        sorting_method=params.sorting_method,
    )
    return admin_data_subject_request_page_response(page, params)


@router.post(
    "/{user_id}/data-subject-requests",
    operation_id="admin_users_create_data_subject_request",
    response_model=AdminDataSubjectRequestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a data-subject request and send a code to the registered phone.",
)
async def admin_users_create_data_subject_request(
    user_id: UUID,
    body: AdminDataSubjectRequestCreateRequest,
    staff: RunnerDep,
    use_case: CreateDataSubjectRequestUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminDataSubjectRequestResponse:
    """Roles: super_admin, admin. Sends a 6-digit code by SMS to the registered phone
    (Decision Q-ADMIN-USERS-2); the request is executed only after the code is confirmed (A12)."""
    created = await use_case.execute(
        staff,
        user_id,
        kind=DataSubjectRequestKind(body.kind),
        received_via=ReceivedVia(body.received_via),
        received_at=body.received_at,
        note=body.note,
    )
    return AdminDataSubjectRequestResponse.from_dto(created)


@router.post(
    "/{user_id}/data-subject-requests/{request_id}/verify",
    operation_id="admin_users_verify_data_subject_request",
    response_model=AdminDataSubjectRequestResponse,
    summary="Confirm the code the person received on the registered phone.",
)
async def admin_users_verify_data_subject_request(
    user_id: UUID,
    request_id: UUID,
    body: AdminDataSubjectRequestVerifyRequest,
    staff: RunnerDep,
    use_case: VerifyDataSubjectRequestUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminDataSubjectRequestResponse:
    """Roles: super_admin, admin. Five wrong codes or 30 minutes without a correct one reject
    the request (Decision D-11); a rejected request is never executed (A12)."""
    verified = await use_case.execute(staff, user_id, request_id, body.code)
    return AdminDataSubjectRequestResponse.from_dto(verified)


@router.post(
    "/{user_id}/data-subject-requests/{request_id}/execute",
    operation_id="admin_users_execute_data_subject_request",
    response_model=AdminDataSubjectRequestResponse,
    summary='Run "Export data" or "Execute deletion" for a verified request.',
)
async def admin_users_execute_data_subject_request(
    user_id: UUID,
    request_id: UUID,
    staff: RunnerDep,
    use_case: ExecuteDataSubjectRequestUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminDataSubjectRequestResponse:
    """Roles: super_admin, admin. Export: a `staff` export due in 10 working days. Deletion: a
    `staff` deletion with reason `data_subject_request`; sign-in is blocked at once and erasure
    completes within 15 working days; data tied to an open complaint or legal hold is kept
    (`partially_held`). Both are logged (R7)."""
    executed = await use_case.execute(staff, user_id, request_id)
    return AdminDataSubjectRequestResponse.from_dto(executed)
