"""`/v1/admin/incidents/{incident_id}/user-notices`: notify the affected users (incidents.admin.yaml;
BRQ-13 S5 step 3, R10, AC11, 4.6). Admin only (Q-INCIDENTS-3): moderator and support get 403
`FORBIDDEN`."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Path
from fastapi import status as http_status

from app.modules.incidents.api.dependencies import IncidentStaffDep, NotifyUsersUseCaseDep
from app.modules.incidents.api.schemas import (
    AdminIncidentResponse,
    AdminIncidentUserNoticeRequest,
)

router = APIRouter(prefix="/admin/incidents", tags=["admin_incidents"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]


@router.post(
    "/{incident_id}/user-notices",
    operation_id="admin_incidents_notify_users",
    response_model=AdminIncidentResponse,
    status_code=http_status.HTTP_202_ACCEPTED,
    summary="Notify affected users in-app and by push / SMS.",
)
async def admin_incidents_notify_users(
    incident_id: Annotated[UUID, Path()],
    body: AdminIncidentUserNoticeRequest,
    staff: IncidentStaffDep,
    use_case: NotifyUsersUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminIncidentResponse:
    """Sends the notice immediately through notifications `IncidentNoticeService` to the listed
    users or to all active users, in each recipient's language, in-app plus push, and SMS when
    chosen. Records the `notify_users` step and `users_notified_at` in the same transaction.
    Roles: super_admin, admin."""
    return AdminIncidentResponse.from_dto(
        await use_case.execute(staff, incident_id, body.to_command())
    )
