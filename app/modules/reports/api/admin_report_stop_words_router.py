from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query, status

from app.common.admin.paging import admin_paging
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.core.authentication import require_staff_roles
from app.modules.reports.api.dependencies import (
    ArchiveAdminStopWordUseCaseDep,
    CreateAdminStopWordUseCaseDep,
    ListAdminStopWordsUseCaseDep,
    UpdateAdminStopWordUseCaseDep,
)
from app.modules.reports.api.schemas import (
    AdminReportReasonRequest,
    AdminReportStopWord,
    AdminReportStopWordCreateRequest,
    AdminReportStopWordLanguage,
    AdminReportStopWordPageResponse,
    AdminReportStopWordSeverity,
    AdminReportStopWordUpdateRequest,
    admin_report_stop_word_page_response,
)
from app.modules.reports.domain.entities import StopWordFilter
from app.modules.reports.domain.enums import StopWordLanguage, StopWordSeverity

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
WriterDep = Annotated[
    StaffPrincipal,
    Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR)),
]
StopWordIdPath = Annotated[UUID, Path()]


@router.get(
    "/stop-words",
    operation_id="admin_reports_list_stop_words",
    response_model=AdminReportStopWordPageResponse,
    summary="The KZ/RU/EN stop-word list.",
)
async def admin_reports_list_stop_words(
    staff: ReaderDep,
    use_case: ListAdminStopWordsUseCaseDep,
    params: Annotated[PaginationParams, Depends(admin_paging("term", SortingMethod.ASC))],
    q: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    language: Annotated[AdminReportStopWordLanguage | None, Query()] = None,
    severity: Annotated[AdminReportStopWordSeverity | None, Query()] = None,
    state: Annotated[Literal["active", "archived"], Query()] = "active",
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportStopWordPageResponse:
    """Roles: super_admin, admin, moderator, support (read-only). Sort keys: `term` (default),
    `added_at`, `updated_at`. `q` matches inside the normalized term."""
    page = await use_case.execute(
        StopWordFilter(
            archived=state == "archived",
            query=q,
            language=None if language is None else StopWordLanguage(language.value),
            severity=None if severity is None else StopWordSeverity(severity.value),
        ),
        offset=(params.page_number - 1) * params.limit,
        limit=params.limit,
        sort_key=params.sort_key,
        sorting_method=params.sorting_method,
    )
    return admin_report_stop_word_page_response(page, params)


@router.post(
    "/stop-words",
    operation_id="admin_reports_create_stop_word",
    response_model=AdminReportStopWord,
    status_code=status.HTTP_201_CREATED,
    summary="Add a stop word.",
)
async def admin_reports_create_stop_word(
    body: AdminReportStopWordCreateRequest,
    staff: WriterDep,
    use_case: CreateAdminStopWordUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportStopWord:
    """`clear` matches refuse publication citing P19; `ambiguous` matches send the event to
    human review (BRQ-04 S5 steps 2–3). Emits `reports.stop_word.changed`; audited (R11).
    Roles: super_admin, admin, moderator."""
    return AdminReportStopWord.from_dto(await use_case.execute(staff, body.to_command()))


@router.patch(
    "/stop-words/{stop_word_id}",
    operation_id="admin_reports_update_stop_word",
    response_model=AdminReportStopWord,
    summary="Edit a stop word (tune the list).",
)
async def admin_reports_update_stop_word(
    stop_word_id: StopWordIdPath,
    body: AdminReportStopWordUpdateRequest,
    staff: WriterDep,
    use_case: UpdateAdminStopWordUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportStopWord:
    """Changes the term or its severity, e.g. after a legitimate text matched (A15). Emits
    `reports.stop_word.changed`; audited. Roles: super_admin, admin, moderator."""
    return AdminReportStopWord.from_dto(
        await use_case.execute(staff, stop_word_id, body.to_command())
    )


@router.post(
    "/stop-words/{stop_word_id}/archive",
    operation_id="admin_reports_archive_stop_word",
    response_model=AdminReportStopWord,
    summary="Remove a stop word from screening.",
)
async def admin_reports_archive_stop_word(
    stop_word_id: StopWordIdPath,
    body: AdminReportReasonRequest,
    staff: WriterDep,
    use_case: ArchiveAdminStopWordUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminReportStopWord:
    """Soft removal (`archived_at`); archived terms are not used. Emits
    `reports.stop_word.changed`; audited with the reason. Roles: super_admin, admin,
    moderator."""
    return AdminReportStopWord.from_dto(await use_case.execute(staff, stop_word_id, body.reason))
