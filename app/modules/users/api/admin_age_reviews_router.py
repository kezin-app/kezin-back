from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header

from app.common.admin.paging import admin_paging
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.pagination.schemas import PaginationParams
from app.core.authentication import CurrentStaffDep, require_staff_roles
from app.modules.users.api.dependencies import (
    DecideAgeReviewUseCaseDep,
    ListAgeReviewsUseCaseDep,
)
from app.modules.users.api.schemas import (
    AdminAgeReview,
    AdminAgeReviewDecisionRequest,
    AdminAgeReviewPageResponse,
    AdminAgeReviewStatus,
    admin_age_review_page_response,
)
from app.modules.users.domain.enums import AgeReviewStatus

router = APIRouter(prefix="/admin/age-reviews", tags=["admin_users"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
DecisionStaffDep = Annotated[
    StaffPrincipal,
    Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR)),
]


@router.get(
    "",
    operation_id="admin_users_list_age_reviews",
    response_model=AdminAgeReviewPageResponse,
    summary="List flagged re-registration attempts with another date of birth.",
)
async def admin_users_list_age_reviews(
    staff: CurrentStaffDep,
    use_case: ListAgeReviewsUseCaseDep,
    params: Annotated[PaginationParams, Depends(admin_paging("created_at"))],
    status: AdminAgeReviewStatus | None = None,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAgeReviewPageResponse:
    """Roles: super_admin, admin, moderator, support (read-only). The moderator queue of
    BRQ-01 A14 / AC10."""
    page = await use_case.execute(
        None if status is None else AgeReviewStatus(status),
        offset=(params.page_number - 1) * params.limit,
        limit=params.limit,
        sort_key=params.sort_key,
        sorting_method=params.sorting_method,
    )
    return admin_age_review_page_response(page, params)


@router.post(
    "/{review_id}/decision",
    operation_id="admin_users_decide_age_review",
    response_model=AdminAgeReview,
    summary="Keep the refusal or lift the identity flag.",
)
async def admin_users_decide_age_review(
    review_id: UUID,
    body: AdminAgeReviewDecisionRequest,
    staff: DecisionStaffDep,
    use_case: DecideAgeReviewUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAgeReview:
    """Roles: super_admin, admin, moderator. `refused` keeps the 30-day flag; `allowed` lifts it
    so the person may register again (Decision Q-USERS-1). Audited with the note."""
    result = await use_case.execute(staff, review_id, AgeReviewStatus(body.decision), body.note)
    return AdminAgeReview.from_dto(result)
