from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.common.admin.paging import admin_paging
from app.common.pagination.schemas import PaginationParams
from app.core.authentication import CurrentStaffDep
from app.modules.blocks.api.dependencies import ListAdminBlocksUseCaseDep
from app.modules.blocks.api.schemas import AdminBlockPageResponse
from app.modules.blocks.application.use_cases.list_admin_blocks import SORT_KEY
from app.modules.blocks.domain.entities import BlockDirection

router = APIRouter(prefix="/admin/blocks", tags=["admin_blocks"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]


@router.get(
    "",
    operation_id="admin_blocks_list_blocks",
    response_model=AdminBlockPageResponse,
    summary="Blocks made by or against a user.",
)
async def admin_blocks_list_blocks(
    staff: CurrentStaffDep,
    use_case: ListAdminBlocksUseCaseDep,
    params: Annotated[PaginationParams, Depends(admin_paging(SORT_KEY))],
    user_id: Annotated[UUID, Query()],
    direction: Annotated[BlockDirection, Query()],
    accept_language: AcceptLanguageHeader = None,
) -> AdminBlockPageResponse:
    """`direction=by`: users this user blocked; `against`: users who blocked this user
    (S3 step 2). Neither party is ever told (BRQ-11 R6); the view is access-logged
    (`blocks_view`). Sort keys: `created_at` (default). Roles: super_admin, admin, moderator,
    support (read-only). Errors: INVALID_SORT_KEY (422), FORBIDDEN (403).
    Trace: BRQ-13 S3 step 2, R7; BRQ-11 4.7."""
    return AdminBlockPageResponse.from_dto(
        await use_case.execute(staff, user_id, direction, params)
    )
