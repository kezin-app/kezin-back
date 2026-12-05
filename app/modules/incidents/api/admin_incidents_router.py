"""`/v1/admin/incidents`: register, list and read incidents (incidents.admin.yaml; BRQ-13 S5).

Admin only (Q-INCIDENTS-3): every route takes `IncidentStaffDep` (super_admin, admin); moderator
and support get 403 `FORBIDDEN`. The other operations of the resource (steps, authority notice,
user notices, close) live in their own `admin_incident_<resource>_router.py` files with the same
dependency, so each story adds a file and one line in `app/main.py`.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path
from fastapi import status as http_status

from app.common.admin.paging import admin_paging
from app.common.pagination.schemas import PaginationParams
from app.modules.incidents.api.dependencies import (
    CreateIncidentUseCaseDep,
    GetIncidentUseCaseDep,
    IncidentStaffDep,
    ListIncidentsUseCaseDep,
)
from app.modules.incidents.api.schemas import (
    AdminIncidentCreateRequest,
    AdminIncidentPageResponse,
    AdminIncidentResponse,
    AdminIncidentStatus,
    status_filter,
)
from app.modules.incidents.application.dto import ListIncidentsQuery

router = APIRouter(prefix="/admin/incidents", tags=["admin_incidents"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
IncidentListParams = Annotated[PaginationParams, Depends(admin_paging("discovered_at"))]


@router.get(
    "",
    operation_id="admin_incidents_list_incidents",
    response_model=AdminIncidentPageResponse,
    summary="List incidents with their countdown state.",
)
async def admin_incidents_list_incidents(
    _staff: IncidentStaffDep,
    request: IncidentListParams,
    use_case: ListIncidentsUseCaseDep,
    status: AdminIncidentStatus | None = None,
    accept_language: AcceptLanguageHeader = None,
) -> AdminIncidentPageResponse:
    """Sort keys: `discovered_at` (default), `authority_due_at`. `is_authority_overdue` comes from
    the server clock. Roles: super_admin, admin."""
    page = await use_case.execute(ListIncidentsQuery(request=request, status=status_filter(status)))
    return AdminIncidentPageResponse.from_dto(page)


@router.post(
    "",
    operation_id="admin_incidents_create_incident",
    response_model=AdminIncidentResponse,
    status_code=http_status.HTTP_201_CREATED,
    summary="Register a security incident and start the countdown.",
)
async def admin_incidents_create_incident(
    body: AdminIncidentCreateRequest,
    staff: IncidentStaffDep,
    use_case: CreateIncidentUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminIncidentResponse:
    """`authority_due_at` = discovered_at + 1 working day on the official calendar (AC11).
    Emits `incidents.incident.registered`. Roles: super_admin, admin."""
    return AdminIncidentResponse.from_dto(await use_case.execute(staff, body.to_command()))


@router.get(
    "/{incident_id}",
    operation_id="admin_incidents_get_incident",
    response_model=AdminIncidentResponse,
    summary="An incident with its checklist and step log.",
)
async def admin_incidents_get_incident(
    incident_id: Annotated[UUID, Path()],
    _staff: IncidentStaffDep,
    use_case: GetIncidentUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminIncidentResponse:
    """Roles: super_admin, admin."""
    return AdminIncidentResponse.from_dto(await use_case.execute(incident_id))
