"""`/v1/admin/incidents/{incident_id}/close`: close an incident with root cause and fix
(incidents.admin.yaml; BRQ-13 S5 step 4, A14, R6, 4.6). Admin only (Q-INCIDENTS-3): moderator
and support get 403 `FORBIDDEN`."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Path

from app.modules.incidents.api.dependencies import CloseIncidentUseCaseDep, IncidentStaffDep
from app.modules.incidents.api.schemas import AdminIncidentCloseRequest, AdminIncidentResponse

router = APIRouter(prefix="/admin/incidents", tags=["admin_incidents"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]


@router.post(
    "/{incident_id}/close",
    operation_id="admin_incidents_close_incident",
    response_model=AdminIncidentResponse,
    summary="Close an incident with root cause and fix.",
)
async def admin_incidents_close_incident(
    incident_id: Annotated[UUID, Path()],
    body: AdminIncidentCloseRequest,
    staff: IncidentStaffDep,
    use_case: CloseIncidentUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminIncidentResponse:
    """A personal-data breach closes only after authority and user notification and
    remediation; `not_personal_data_breach` closes with its justification (A14). Closed incidents
    cannot be reopened, edited or deleted. Roles: super_admin, admin."""
    return AdminIncidentResponse.from_dto(
        await use_case.execute(staff, incident_id, body.to_command())
    )
