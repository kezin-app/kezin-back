from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query, Response

from app.common.idempotency.dependency import IdempotentRequest
from app.common.idempotency.openapi import IDEMPOTENCY_RESPONSES
from app.common.idempotency.responses import stored_http_response
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.core.authentication import CurrentUserIdDep
from app.core.idempotency import idempotent
from app.modules.attendances.api.dependencies import (
    GetMyAttendanceUseCaseDep,
    GetQrCodeUseCaseDep,
    GetSummaryUseCaseDep,
    ListRosterUseCaseDep,
    SubmitCheckOffUseCaseDep,
    SubmitScanUseCaseDep,
)
from app.modules.attendances.api.schemas import (
    AttendanceCheckOffRequest,
    AttendanceMeResponse,
    AttendanceQrCodeResponse,
    AttendanceRosterPageResponse,
    AttendanceScanRequest,
    AttendanceScanResponse,
    AttendanceSummaryResponse,
    scan_response_body,
)

router = APIRouter(tags=["attendances"])

EventIdPath = Annotated[UUID, Path(description="Event id.")]
PageNumberQuery = Annotated[int, Query(ge=1)]
LimitQuery = Annotated[int, Query(ge=1, le=100)]
SortingMethodQuery = Annotated[SortingMethod, Query()]
SortKeyQuery = Annotated[str, Query(min_length=1, description="Allowed values: display_name.")]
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


@router.post(
    "/events/{event_id}/attendance/scans",
    operation_id="attendances_submit_scan",
    response_model=AttendanceScanResponse,
    summary="Submit an in-app QR scan",
    responses=IDEMPOTENCY_RESPONSES,
)
async def attendances_submit_scan(
    event_id: EventIdPath,
    body: AttendanceScanRequest,
    user_id: CurrentUserIdDep,
    idempotency: Annotated[IdempotentRequest, Depends(idempotent("attendances_submit_scan"))],
    use_case: SubmitScanUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> Response:
    """The Kezin scanner's scan of the path event's QR. Going participant: the record is created
    or merged with method qr (checked_in) or already has it (already_recorded). Not a
    participant: join_available, or with join_and_check_in the scanner join and the record in one
    transaction (joined_and_checked_in). A replay with the same Idempotency-Key returns the first
    result. No location is accepted or stored. Errors: EVENT_NOT_FOUND (404), QR_CODE_INVALID
    (422), QR_CODE_OTHER_EVENT, QR_CODE_NOT_YET_VALID, QR_CODE_EXPIRED, ORGANIZER_CANNOT_SCAN,
    ATTENDANCE_NOT_AVAILABLE, SCAN_JOIN_EVENT_STARTED, SCAN_JOIN_APPROVAL_ONLY,
    GENDER_NOT_DECLARED, EVENT_FULL (409), EVENT_RESTRICTION_NOT_MET, PRIVATE_EVENT_JOIN_RIGHT_REQUIRED,
    PHONE_VERIFICATION_REQUIRED, RISK_ACKNOWLEDGMENT_REQUIRED (403), IDEMPOTENCY_KEY_REUSED,
    IDEMPOTENCY_KEY_IN_PROGRESS (409). Trace: BRQ-06 S1 steps 2-3, A1, A2, A3, A5, A6, R1, R2,
    R4, R10, 4.9, AC1-AC4, AC12; BRQ-05 A13, R7, AC16."""
    stored = await use_case.execute(
        user_id, event_id, body.to_command(), idempotency, scan_response_body
    )
    return stored_http_response(stored)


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


@router.get(
    "/events/{event_id}/attendance/roster",
    operation_id="attendances_list_roster",
    response_model=AttendanceRosterPageResponse,
    summary="List «Кто был» rows (organizer)",
)
async def attendances_list_roster(
    event_id: EventIdPath,
    user_id: CurrentUserIdDep,
    use_case: ListRosterUseCaseDep,
    page_number: PageNumberQuery = 1,
    limit: LimitQuery = 20,
    sorting_method: SortingMethodQuery = SortingMethod.ASC,
    sort_key: SortKeyQuery = "display_name",
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> AttendanceRosterPageResponse:
    """Organizer only, from start. The Organizer first (ticked, locked, method author once
    created at start), then every going participant with the check state and methods; waitlisted
    and pending users are never listed. After end + 24 h every row is editable = false. Names and
    avatars only. Allowed sort_key: display_name. Errors: EVENT_NOT_FOUND (404),
    NOT_EVENT_ORGANIZER (403), ATTENDANCE_NOT_AVAILABLE (409), CHECK_OFF_NOT_OPEN (409),
    INVALID_SORT_KEY (422). Trace: BRQ-06 S2 step 1, A7, R3, R11, AC6, AC7, AC14."""
    params = BaseListRequest(
        page_number=page_number, limit=limit, sorting_method=sorting_method, sort_key=sort_key
    )
    return AttendanceRosterPageResponse.from_dto(await use_case.execute(user_id, event_id, params))


@router.post(
    "/events/{event_id}/attendance/check-off",
    operation_id="attendances_submit_check_off",
    response_model=AttendanceSummaryResponse,
    summary="Tick / untick participants in «Кто был» (organizer)",
)
async def attendances_submit_check_off(
    event_id: EventIdPath,
    body: AttendanceCheckOffRequest,
    user_id: CurrentUserIdDep,
    use_case: SubmitCheckOffUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> AttendanceSummaryResponse:
    """Organizer only, inside [start, end + 24 h). Ticking creates the record or adds method
    checkoff to a qr record; unticking removes the record, and a record that holds qr only with
    confirm_qr_removal = true. Only going participants; the Organizer's row cannot change. Every
    add and removal is logged. Returns the new summary. Errors: EVENT_NOT_FOUND (404),
    NOT_EVENT_ORGANIZER (403), ATTENDANCE_NOT_AVAILABLE, CHECK_OFF_NOT_OPEN,
    CHECK_OFF_WINDOW_CLOSED, ATTENDANCE_AUTHOR_RECORD_LOCKED,
    ATTENDANCE_QR_REMOVAL_CONFIRMATION_REQUIRED (409), ATTENDANCE_USER_NOT_PARTICIPANT (422).
    Trace: BRQ-06 S2 step 2, S3 step 1, A3, A7, R1, R3, R4, R5, R11, 4.7, AC3, AC5, AC6, AC7,
    AC13."""
    return AttendanceSummaryResponse.from_dto(
        await use_case.execute(user_id, event_id, body.to_command())
    )
