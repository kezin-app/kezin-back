from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.common.admin.paging import admin_paging
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.pagination.schemas import PaginationParams
from app.core.authentication import require_staff_roles
from app.modules.audits.api.dependencies import (
    GetActionEntryUseCaseDep,
    ListAccessEntriesUseCaseDep,
    ListActionEntriesUseCaseDep,
)
from app.modules.audits.api.schemas import (
    AccessKind,
    ActionCode,
    AdminAuditAccessEntryPageResponse,
    AdminAuditActionEntry,
    AdminAuditActionEntryPageResponse,
    ModuleName,
)
from app.modules.audits.domain.entities import AccessEntryFilter, ActionEntryFilter

# Read-only: the audit log has no create, edit or delete operation (BRQ-13 R6, AC6). Every route
# names its roles with `require_staff_roles` (Q-AUDITS-1).
router = APIRouter(prefix="/admin/audits", tags=["admin_audits"])

AuditListParams = Annotated[PaginationParams, Depends(admin_paging("occurred_at"))]

ActionLogReader = Annotated[
    StaffPrincipal,
    Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR)),
]
AccessLogReader = Annotated[
    StaffPrincipal, Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN))
]


@router.get(
    "/actions",
    operation_id="admin_audits_list_action_entries",
    response_model=AdminAuditActionEntryPageResponse,
    summary="Search the staff action log.",
)
async def admin_audits_list_action_entries(
    _staff: ActionLogReader,
    request: AuditListParams,
    use_case: ListActionEntriesUseCaseDep,
    actor_id: UUID | None = None,
    action: Annotated[ActionCode | None, Query()] = None,
    module: Annotated[ModuleName | None, Query()] = None,
    object_type: Annotated[str | None, Query(max_length=40)] = None,
    object_id: UUID | None = None,
    case_id: UUID | None = None,
    is_emergency: bool | None = None,
    from_: Annotated[datetime | None, Query(alias="from")] = None,
    to: datetime | None = None,
) -> AdminAuditActionEntryPageResponse:
    entry_filter = ActionEntryFilter(
        actor_id=actor_id,
        action=action,
        module=module,
        object_type=object_type,
        object_id=object_id,
        case_id=case_id,
        is_emergency=is_emergency,
        occurred_from=from_,
        occurred_to=to,
    )
    return AdminAuditActionEntryPageResponse.from_dto(await use_case.execute(entry_filter, request))


@router.get(
    "/actions/{entry_id}",
    operation_id="admin_audits_get_action_entry",
    response_model=AdminAuditActionEntry,
    summary="One action entry with its details and chain hash.",
)
async def admin_audits_get_action_entry(
    entry_id: UUID,
    _staff: ActionLogReader,
    use_case: GetActionEntryUseCaseDep,
) -> AdminAuditActionEntry:
    return AdminAuditActionEntry.from_dto(await use_case.execute(entry_id))


@router.get(
    "/access",
    operation_id="admin_audits_list_access_entries",
    response_model=AdminAuditAccessEntryPageResponse,
    summary="Search the access log (profile views, exports, deletions).",
)
async def admin_audits_list_access_entries(
    staff: AccessLogReader,
    request: AuditListParams,
    use_case: ListAccessEntriesUseCaseDep,
    actor_id: UUID | None = None,
    object_type: Annotated[str | None, Query(max_length=40)] = None,
    object_id: UUID | None = None,
    access_kind: AccessKind | None = None,
    from_: Annotated[datetime | None, Query(alias="from")] = None,
    to: datetime | None = None,
) -> AdminAuditAccessEntryPageResponse:
    entry_filter = AccessEntryFilter(
        actor_id=actor_id,
        object_type=object_type,
        object_id=object_id,
        access_kind=access_kind,
        occurred_from=from_,
        occurred_to=to,
    )
    return AdminAuditAccessEntryPageResponse.from_dto(
        await use_case.execute(staff, entry_filter, request)
    )
