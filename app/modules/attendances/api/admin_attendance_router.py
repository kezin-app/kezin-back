from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path

from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.core.authentication import require_staff_roles
from app.modules.attendances.api.dependencies import (
    CreateCorrectionUseCaseDep,
    GetEventAttendanceUseCaseDep,
)
from app.modules.attendances.api.schemas import (
    AdminAttendanceCorrectionRequest,
    AdminAttendanceResponse,
)
from app.modules.attendances.application.operations.load_staff_attendance_operation import (
    CORRECTING_ROLES,
)

router = APIRouter(prefix="/admin/events/{event_id}/attendance", tags=["admin_attendances"])

EventIdPath = Annotated[UUID, Path()]
AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
AttendanceReaderDep = Annotated[
    StaffPrincipal,
    Depends(
        require_staff_roles(
            StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR, StaffRole.SUPPORT
        )
    ),
]
AttendanceCorrectorDep = Annotated[
    StaffPrincipal,
    Depends(require_staff_roles(*CORRECTING_ROLES)),
]


@router.get(
    "",
    operation_id="admin_attendances_get_event_attendance",
    response_model=AdminAttendanceResponse,
    summary="The Attendance tab of an event.",
)
async def admin_attendances_get_event_attendance(
    event_id: EventIdPath,
    staff: AttendanceReaderDep,
    use_case: GetEventAttendanceUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAttendanceResponse:
    """The Organizer's automatic record (always locked, A22) and every participant with their
    record and earlier corrections (S7 step 1). Errors: EVENT_NOT_FOUND (404),
    ATTENDANCE_NOT_AVAILABLE (409), FORBIDDEN (403).
    Roles: super_admin, admin, moderator, support (read-only)."""
    return AdminAttendanceResponse.from_dto(await use_case.execute(staff, event_id))


@router.post(
    "/corrections",
    operation_id="admin_attendances_create_correction",
    response_model=AdminAttendanceResponse,
    summary="Add or remove a participant's Attendance Record after the window.",
)
async def admin_attendances_create_correction(
    event_id: EventIdPath,
    body: AdminAttendanceCorrectionRequest,
    staff: AttendanceCorrectorDep,
    use_case: CreateCorrectionUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAttendanceResponse:
    """`add` creates a record with method `moderator`, `remove` deletes a participant's record
    (S7 steps 2-3), with a mandatory reason and an optional case link; the log, the audit entry,
    the recomputed recording status and `attendances.recording.corrected` commit together.
    Roles: super_admin, admin, moderator."""
    return AdminAttendanceResponse.from_dto(
        await use_case.execute(staff, event_id, body.to_command())
    )
