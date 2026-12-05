from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Path

from app.core.authentication import CurrentUserIdDep
from app.modules.attendances.api.dependencies import (
    GetMyAttendanceUseCaseDep,
    GetQrCodeUseCaseDep,
    GetSummaryUseCaseDep,
)
from app.modules.attendances.api.schemas import (
    AttendanceMeResponse,
    AttendanceQrCodeResponse,
    AttendanceSummaryResponse,
)

router = APIRouter(tags=["attendances"])

EventIdPath = Annotated[UUID, Path(description="Event id.")]
AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
ClientPlatformHeader = Annotated[
    Literal["ios", "android", "web"] | None,
    Header(
        alias="X-Client-Platform",
        description="Client platform, used for the version gate and per-platform config.",
    ),
]
AppVersionHeader = Annotated[
    str | None,
    Header(
        alias="X-App-Version",
        pattern=r"^\d+\.\d+\.\d+$",
        description="Installed app version (semver). Trace BRQ-01 S9, R15.",
    ),
]


@router.get(
    "/events/{event_id}/attendance/qr-code",
    operation_id="attendances_get_qr_code",
    response_model=AttendanceQrCodeResponse,
    summary="Get the event QR check-in code (organizer)",
)
async def attendances_get_qr_code(
    event_id: EventIdPath,
    user_id: CurrentUserIdDep,
    use_case: GetQrCodeUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> AttendanceQrCodeResponse:
    """Organizer only, published event. The opaque check-in token (derived with a server key,
    never stored, no location), its validity [start - 1 h, end + 2 h] and state, and the live
    counters without the Organizer. Errors: EVENT_NOT_FOUND (404), NOT_EVENT_ORGANIZER (403),
    ATTENDANCE_NOT_AVAILABLE (409). Trace: BRQ-06 S1 step 1, S1 step 3, R1, R2, 4.7, 4.9."""
    return AttendanceQrCodeResponse.from_dto(await use_case.execute(user_id, event_id))


@router.get(
    "/events/{event_id}/attendance/me",
    operation_id="attendances_get_my_attendance",
    response_model=AttendanceMeResponse,
    summary="Get my Attendance Record for an event",
)
async def attendances_get_my_attendance(
    event_id: EventIdPath,
    user_id: CurrentUserIdDep,
    use_case: GetMyAttendanceUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> AttendanceMeResponse:
    """The caller's own record (methods, time) and the QR window. Errors: EVENT_NOT_FOUND (404).
    Trace: BRQ-06 S1 step 3, R2, R4."""
    return AttendanceMeResponse.from_dto(await use_case.execute(user_id, event_id))


@router.get(
    "/events/{event_id}/attendance/summary",
    operation_id="attendances_get_summary",
    response_model=AttendanceSummaryResponse,
    summary="Get the attendance summary (organizer)",
)
async def attendances_get_summary(
    event_id: EventIdPath,
    user_id: CurrentUserIdDep,
    use_case: GetSummaryUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> AttendanceSummaryResponse:
    """Organizer only. N = records with the Organizer's automatic record, M = going participants
    plus the Organizer, the check-off window and phase and the recording status. No percent.
    Errors: EVENT_NOT_FOUND (404), NOT_EVENT_ORGANIZER (403), ATTENDANCE_NOT_AVAILABLE (409).
    Trace: BRQ-06 S2 step 2, S4 step 1, R3, R6, R8, R11, AC9, AC14, AC15."""
    return AttendanceSummaryResponse.from_dto(await use_case.execute(user_id, event_id))
