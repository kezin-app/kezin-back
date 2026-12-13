from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header

from app.common.admin.paging import admin_paging
from app.common.localization.service import get_locale
from app.common.pagination.schemas import PaginationParams
from app.core.authentication import CurrentStaffDep
from app.modules.notifications.api.dependencies import (
    ListStaffAlertsUseCaseDep,
    MarkStaffAlertReadUseCaseDep,
)
from app.modules.notifications.api.schemas import (
    AdminStaffAlert,
    AdminStaffAlertPageResponse,
    AdminStaffAlertType,
)
from app.modules.notifications.domain.enums import StaffAlertType

router = APIRouter(prefix="/admin/notifications/staff-alerts", tags=["admin_notifications"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]


# Declared for the contract; `require_staff_roles` reads it (Decision D-37).
BackgroundRequestHeader = Annotated[
    bool | None,
    Header(
        alias="X-Background-Request",
        description="`true` on a poll: not activity for the 30-minute idle expiry.",
    ),
]


@router.get(
    "",
    operation_id="admin_notifications_list_staff_alerts",
    response_model=AdminStaffAlertPageResponse,
    summary="Alerts addressed to the signed-in staff member.",
)
async def admin_notifications_list_staff_alerts(
    staff: CurrentStaffDep,
    use_case: ListStaffAlertsUseCaseDep,
    params: Annotated[PaginationParams, Depends(admin_paging("created_at"))],
    unread_only: bool = False,
    alert_type: AdminStaffAlertType | None = None,
    accept_language: AcceptLanguageHeader = None,
    x_background_request: BackgroundRequestHeader = None,
) -> AdminStaffAlertPageResponse:
    """Newest first; `unread_only` for the badge in the sidebar. Sort keys: `created_at`
    (default). Roles: super_admin, admin, moderator, support (each sees alerts addressed to their
    role or to them). Errors: INVALID_SORT_KEY (422). Trace: BRQ-13 A2, A13, A14, A17, AC3,
    AC13."""
    page = await use_case.execute(
        staff,
        params,
        unread_only=unread_only,
        alert_type=None if alert_type is None else StaffAlertType(alert_type),
        language=get_locale(),
    )
    return AdminStaffAlertPageResponse.from_dto(page)


@router.post(
    "/{alert_id}/read",
    operation_id="admin_notifications_mark_staff_alert_read",
    response_model=AdminStaffAlert,
    summary="Mark an alert as read for the signed-in staff member.",
)
async def admin_notifications_mark_staff_alert_read(
    alert_id: UUID,
    staff: CurrentStaffDep,
    use_case: MarkStaffAlertReadUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminStaffAlert:
    """Read state is per staff member. Idempotent. Roles: super_admin, admin, moderator,
    support. Errors: ADMIN_STAFF_ALERT_NOT_FOUND (404). Trace: BRQ-13 A2."""
    return AdminStaffAlert.from_dto(await use_case.execute(staff, alert_id, get_locale()))
