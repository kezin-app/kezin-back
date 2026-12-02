from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query, Response, status

from app.common.idempotency.dependency import IdempotentRequest
from app.common.idempotency.openapi import IDEMPOTENCY_RESPONSES
from app.common.idempotency.responses import stored_http_response
from app.core.authentication import (
    CurrentUserIdDep,
    RestrictedSessionAllowed,
    RestrictedSessionUserIdDep,
)
from app.core.idempotency import idempotent
from app.core.security import guest_rate_limit
from app.modules.reports.api.dependencies import (
    CreateAppealUseCaseDep,
    CreateGuestComplaintUseCaseDep,
    CreateInvitationSpamReportUseCaseDep,
    CreateReportUseCaseDep,
    GetAutomatedDecisionUseCaseDep,
    GetReportCaseUseCaseDep,
    GetReportDecisionUseCaseDep,
    ListReportCategoriesUseCaseDep,
    ReportCategoryListDep,
)
from app.modules.reports.api.schemas import (
    ReportAppealCreateRequest,
    ReportAutomatedDecisionResponse,
    ReportCaseCreatedResponse,
    ReportCaseResponse,
    ReportCategoryPageResponse,
    ReportCreateRequest,
    ReportDecisionResponse,
    ReportGuestComplaintRequest,
    ReportGuestComplaintResponse,
    ReportInvitationSpamRequest,
    ReportTargetType,
)
from app.modules.reports.domain.enums import TargetType

# The `/v1/appeals` routes of story 10 and the other `/v1/reports` routes of stories 6, 8 and 9
# are added to this router; it is registered in `app/main.py`.
router = APIRouter(prefix="/reports", tags=["reports"])
# `/v1/appeals` (reports_create_appeal) is a second router of the module.
appeals_router = APIRouter(prefix="/appeals", tags=["reports"])

# `reports_list_categories` is guest-callable (`security: []`): no dependency reads the
# `Authorization` header.
NO_SECURITY: dict[str, Any] = {"security": []}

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
ClientInstanceHeader = Annotated[
    str | None,
    Header(
        alias="X-Client-Instance",
        min_length=16,
        max_length=64,
        description=(
            "Random value generated per app install, used only as a rate-limit key for guests; "
            "never stored with any user data or analytics."
        ),
    ),
]


@router.get(
    "/categories",
    operation_id="reports_list_categories",
    response_model=ReportCategoryPageResponse,
    summary="List the report categories allowed for a target type",
    openapi_extra=NO_SECURITY,
    dependencies=[Depends(guest_rate_limit())],
)
async def reports_list_categories(
    target_type: Annotated[ReportTargetType, Query(description="Target the report is about.")],
    use_case: ListReportCategoriesUseCaseDep,
    request: ReportCategoryListDep,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ReportCategoryPageResponse:
    """Selectable categories R1-R17 of the target type, localized, in display order; r10 never.
    Sort key `position` (default). Errors: INVALID_SORT_KEY (422), RATE_LIMITED (429).
    Trace: BRQ-11 S1 step 2, R1, A5, A12, AC2; BRQ-01 A6."""
    return ReportCategoryPageResponse.from_dto(
        await use_case.execute(TargetType(target_type.value), request)
    )


@router.post(
    "",
    operation_id="reports_create_report",
    response_model=ReportCaseCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    summary="File a report (ReportForm)",
    responses={
        200: {
            "model": ReportCaseCreatedResponse,
            "description": "Existing case returned (duplicate report A3, or idempotent replay).",
        },
        **IDEMPOTENCY_RESPONSES,
    },
)
async def reports_create_report(
    body: ReportCreateRequest,
    user_id: CurrentUserIdDep,
    idempotency: Annotated[IdempotentRequest, Depends(idempotent("reports_create_report"))],
    use_case: CreateReportUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> Response:
    """Case number and deadline within the request; the same reporter, target and category while
    the earlier case is open returns it with `is_existing` (200). A replay with the same
    `Idempotency-Key` and body returns the first answer.
    Errors: REPORT_TARGET_NOT_FOUND (404), CANNOT_REPORT_OWN_CONTENT (403),
    REPORT_CATEGORY_NOT_ALLOWED, REPORT_TARGET_ID_REQUIRED, REPORT_OFFLINE_DATE_REQUIRED,
    REPORT_EVIDENCE_INVALID, REPORT_IMAGE_RIGHTS_TARGET_INVALID (422),
    IDEMPOTENCY_KEY_REUSED, IDEMPOTENCY_KEY_IN_PROGRESS (409).
    Trace: BRQ-11 S1, R1-R4, A2-A7, A12, AC1, AC2, AC4; BRQ-09 A9; BRQ-01 A15."""
    stored = await use_case.execute(user_id, body.to_command(), idempotency)
    return stored_http_response(stored)


@router.get(
    "/cases/{case_id}",
    operation_id="reports_get_case",
    response_model=ReportCaseResponse,
    summary="Get one of the caller's own cases (report or appeal)",
)
async def reports_get_case(
    case_id: Annotated[UUID, Path(description="Case id.")],
    principal: RestrictedSessionAllowed,
    use_case: GetReportCaseUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ReportCaseResponse:
    """The reporter's (or appellant's) view of a case: case number, target summary, category,
    status, timeline, fixed deadline, reasoned reply and, while the 14-day appeal window is open,
    `can_appeal`. A reporter sees only "Action taken" or "No violation found" about another
    user's sanction (A8). Only the caller's own cases are visible. Allowed in a restricted
    session. Errors: REPORT_CASE_NOT_FOUND (404).
    Trace: BRQ-11 S2, S4 step 2, step 4, R3, R4, A8, AC5, AC12; BRQ-02 S8 step 4, R5, AC14;
    BRQ-10 A10, AC11."""
    return ReportCaseResponse.from_dto(await use_case.execute(principal.user_id, case_id))


@router.get(
    "/decisions/{moderation_action_id}",
    operation_id="reports_get_decision",
    response_model=ReportDecisionResponse,
    summary="Get a moderation decision addressed to the caller",
)
async def reports_get_decision(
    moderation_action_id: Annotated[UUID, Path(description="Moderation action id.")],
    principal: RestrictedSessionAllowed,
    use_case: GetReportDecisionUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ReportDecisionResponse:
    """The affected user's notice of a moderation action: the rule and the facts relied on, the
    duration and the appeal path (14 days from the notice); never the reporter or the reporter's
    text (R4, AC6), never the invitations reported (BRQ-10 R7). Callable by a suspended or banned
    account so it can read the decision and appeal (Q-REPORTS-6). Only the subject user can read
    it. Errors: REPORT_DECISION_NOT_FOUND (404).
    Trace: BRQ-11 4.2, R3, R4, R10, A12, AC6, AC11; BRQ-02 A16; BRQ-01 A19; BRQ-13 S2 step 3,
    A18, AC14."""
    return ReportDecisionResponse.from_dto(
        await use_case.execute(principal.user_id, moderation_action_id)
    )


@router.get(
    "/automated-decisions/{automated_decision_id}",
    operation_id="reports_get_automated_decision",
    response_model=ReportAutomatedDecisionResponse,
    summary="Get an automated decision addressed to the caller",
)
async def reports_get_automated_decision(
    automated_decision_id: Annotated[UUID, Path(description="Automated decision id.")],
    principal: RestrictedSessionAllowed,
    use_case: GetAutomatedDecisionUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ReportAutomatedDecisionResponse:
    """The in-app notice of an automated measure (Approval-only joining, invitation cooldown,
    event auto-hide): what changed, the metric and the threshold (for example "40 % < 50 %"), the
    duration or how to lift it, and "Appeal". Includes the appeal case and its status when one was
    filed. Protected attributes are never inputs (R7) and never shown. Only the affected user can
    read it; allowed in a restricted session.
    Errors: REPORT_AUTOMATED_DECISION_NOT_FOUND (404).
    Trace: BRQ-11 S4 step 1, R7, A10, AC8; BRQ-02 S3 steps 2-5, R5, AC5; BRQ-07 A6, AC8."""
    return ReportAutomatedDecisionResponse.from_dto(
        await use_case.execute(principal.user_id, automated_decision_id)
    )


@router.post(
    "/invitation-spam",
    operation_id="reports_create_invitation_spam_report",
    response_model=ReportCaseCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    summary="One-tap spam report on an in-app invitation",
    responses={
        200: {"model": ReportCaseCreatedResponse, "description": "Existing case returned."},
        **IDEMPOTENCY_RESPONSES,
    },
)
async def reports_create_invitation_spam_report(
    body: ReportInvitationSpamRequest,
    user_id: CurrentUserIdDep,
    idempotency: Annotated[
        IdempotentRequest, Depends(idempotent("reports_create_invitation_spam_report"))
    ],
    use_case: CreateInvitationSpamReportUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> Response:
    """Case on the invitation, category R11, no description, joined to the sender's open
    invitation-report file; the sender gets no notice (BRQ-10 R7). The third such report on one
    sender's invitations within 30 days applies the 30-day invitation cooldown as an automated
    decision. Repeating the report returns the existing case (`is_existing`).
    Errors: REPORT_TARGET_NOT_FOUND (404), IDEMPOTENCY_KEY_REUSED, IDEMPOTENCY_KEY_IN_PROGRESS
    (409).
    Trace: BRQ-11 A13, R2, R7, AC13; BRQ-07 S4 step 4, A6, R5, R10, AC8, AC12; BRQ-10 R7, AC14;
    BRQ-13 S9, A24, A25."""
    stored = await use_case.execute(user_id, body.invitation_id, idempotency)
    return stored_http_response(stored)


@router.post(
    "/guest-complaints",
    operation_id="reports_create_guest_complaint",
    response_model=ReportGuestComplaintResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a guest complaint from the web form",
    openapi_extra=NO_SECURITY,
    dependencies=[Depends(guest_rate_limit())],
)
async def reports_create_guest_complaint(
    body: ReportGuestComplaintRequest,
    use_case: CreateGuestComplaintUseCaseDep,
    app_version: AppVersionHeader = None,
    client_instance: ClientInstanceHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> ReportGuestComplaintResponse:
    """No sign-in. A guest complains about a Published Public Event or about Kezin itself; the
    e-mail is the reply address, kept on the case only. Rate limited per IP and
    `X-Client-Instance`. Errors: REPORT_TARGET_NOT_FOUND (404), REPORT_CATEGORY_NOT_ALLOWED,
    REPORT_TARGET_ID_REQUIRED, REPORT_OFFLINE_DATE_REQUIRED (422), RATE_LIMITED (429).
    Trace: BRQ-11 4.2 (Guest), A1, R2, R3, AC3; BRQ-01 A6, R3; BRQ-13 4.3."""
    return ReportGuestComplaintResponse.from_dto(await use_case.execute(body.to_command()))


@appeals_router.post(
    "",
    operation_id="reports_create_appeal",
    response_model=ReportCaseCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Appeal a reply, a moderation decision or an automated decision",
    responses=IDEMPOTENCY_RESPONSES,
)
async def reports_create_appeal(
    body: ReportAppealCreateRequest,
    user_id: RestrictedSessionUserIdDep,
    idempotency: Annotated[
        IdempotentRequest,
        Depends(idempotent("reports_create_appeal", allow_restricted_session=True)),
    ],
    use_case: CreateAppealUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> Response:
    """A new case of category R15 linked to its subject, with its own number and its own
    20-day `due_at`. Subjects: `case_reply` (14 days from the reply; the original becomes
    Appealed), `moderation_decision` (14 days from the notice), `automated_decision` (also
    `review_due_at` three working days on). One appeal per subject. Callable by a suspended or
    banned account for its own decisions (Q-REPORTS-6).
    Errors: REPORT_APPEAL_SUBJECT_NOT_FOUND (404), REPORT_APPEAL_WINDOW_CLOSED,
    REPORT_APPEAL_ALREADY_FILED, REPORT_APPEAL_NOT_ALLOWED (409), REPORT_EVIDENCE_INVALID (422),
    IDEMPOTENCY_KEY_REUSED, IDEMPOTENCY_KEY_IN_PROGRESS (409).
    Trace: BRQ-11 S2 step 3, S4 steps 2-4, S5 step 3, R3, R7, R10, A10, A12, AC5, AC9, AC11;
    BRQ-02 S3 step 4, R5, A16, S8 step 4; BRQ-13 S2 step 3, A4."""
    stored = await use_case.execute(user_id, body.to_command(), idempotency)
    return stored_http_response(stored)
