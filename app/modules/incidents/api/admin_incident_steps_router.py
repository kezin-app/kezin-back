"""`/v1/admin/incidents/{incident_id}/steps`: record a checklist step (incidents.admin.yaml;
BRQ-13 S5 steps 2-3, R6, A14, 4.6). Admin only (Q-INCIDENTS-3): moderator and support get 403
`FORBIDDEN`."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Path
from fastapi import status as http_status

from app.modules.incidents.api.dependencies import IncidentStaffDep, RecordStepUseCaseDep
from app.modules.incidents.api.schemas import AdminIncidentResponse, AdminIncidentStepCreateRequest

router = APIRouter(prefix="/admin/incidents", tags=["admin_incidents"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]


@router.post(
    "/{incident_id}/steps",
    operation_id="admin_incidents_record_step",
    response_model=AdminIncidentResponse,
    status_code=http_status.HTTP_201_CREATED,
    summary="Mark a checklist step done, with time and evidence.",
)
async def admin_incidents_record_step(
    incident_id: Annotated[UUID, Path()],
    body: AdminIncidentStepCreateRequest,
    staff: IncidentStaffDep,
    use_case: RecordStepUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminIncidentResponse:
    """Appends an immutable step; `note` is a remark or a correction. `contain`,
    `notify_authority` and `remediate` move the status forward; `assess` stores the
    classification; `notify_authority` sets `authority_notified_at`. Roles: super_admin, admin."""
    return AdminIncidentResponse.from_dto(
        await use_case.execute(staff, incident_id, body.to_command())
    )
