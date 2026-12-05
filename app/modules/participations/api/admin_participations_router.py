from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header

from app.common.admin.paging import admin_paging
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.pagination.schemas import PaginationParams
from app.core.authentication import require_staff_roles
from app.modules.participations.api.dependencies import ListAdminParticipationsUseCaseDep
from app.modules.participations.api.schemas import AdminParticipationPageResponse
from app.modules.participations.application.dto import ListAdminParticipationsQuery
from app.modules.participations.domain.enums import AdminParticipationKind

router = APIRouter(prefix="/admin/participations", tags=["admin_participations"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
ParticipationReaderDep = Annotated[
    StaffPrincipal,
    Depends(
        require_staff_roles(
            StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR, StaffRole.SUPPORT
        )
    ),
]
ParticipationListParams = Annotated[PaginationParams, Depends(admin_paging("created_at"))]


@router.get(
    "",
    operation_id="admin_participations_list_participations",
    response_model=AdminParticipationPageResponse,
    summary="Events a user joined, requested or waits for.",
)
async def admin_participations_list_participations(
    staff: ParticipationReaderDep,
    request: ParticipationListParams,
    use_case: ListAdminParticipationsUseCaseDep,
    user_id: UUID,
    kind: AdminParticipationKind | None = None,
    accept_language: AcceptLanguageHeader = None,
) -> AdminParticipationPageResponse:
    """Rows of `participations` and `waitlist_entries` for `user_id` with the event reference
    (S3 step 2 "events organized and joined"). `late_withdrawal` and
    `via_reliability_restriction` are shown to staff only. Sort keys: `created_at` (default),
    `event_start_at`. Roles: super_admin, admin, moderator, support (read-only). Every access is
    recorded in the access log (BRQ-13 R7)."""
    page = await use_case.execute(
        staff, ListAdminParticipationsQuery(request=request, user_id=user_id, kind=kind)
    )
    return AdminParticipationPageResponse.from_dto(page)
