"""`/v1/admin/incidents/{incident_id}/authority-notice` (incidents.admin.yaml; BRQ-13 S5 step 2,
R10). Admin only (Q-INCIDENTS-3): moderator and support get 403 `FORBIDDEN`."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Path

from app.modules.incidents.api.dependencies import (
    GetAuthorityNoticeUseCaseDep,
    IncidentStaffDep,
)
from app.modules.incidents.api.schemas import AdminIncidentAuthorityNoticeResponse

router = APIRouter(prefix="/admin/incidents", tags=["admin_incidents"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]


@router.get(
    "/{incident_id}/authority-notice",
    operation_id="admin_incidents_get_authority_notice",
    response_model=AdminIncidentAuthorityNoticeResponse,
    summary="The prefilled notice to the authorized body.",
)
async def admin_incidents_get_authority_notice(
    incident_id: Annotated[UUID, Path()],
    _staff: IncidentStaffDep,
    use_case: GetAuthorityNoticeUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminIncidentAuthorityNoticeResponse:
    """Doc 10 §16 template prefilled from the incident, in Russian and Kazakh. Sends nothing;
    staff send it outside Kezin and record `notify_authority`. Roles: super_admin, admin."""
    return AdminIncidentAuthorityNoticeResponse.from_dto(await use_case.execute(incident_id))
