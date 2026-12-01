from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Response, status

from app.common.idempotency.dependency import IdempotentRequest
from app.common.idempotency.openapi import IDEMPOTENCY_RESPONSES
from app.common.idempotency.responses import stored_http_response
from app.core.authentication import CurrentUserIdDep
from app.core.idempotency import idempotent
from app.core.security import guest_rate_limit
from app.modules.reports.api.dependencies import (
    CreateReportUseCaseDep,
    ListReportCategoriesUseCaseDep,
    ReportCategoryListDep,
)
from app.modules.reports.api.schemas import (
    ReportCaseCreatedResponse,
    ReportCategoryPageResponse,
    ReportCreateRequest,
    ReportTargetType,
)
from app.modules.reports.domain.enums import TargetType

# The `/v1/appeals` routes of story 10 and the other `/v1/reports` routes of stories 5 and 9 are
# added to this router; it is registered in `app/main.py`.
router = APIRouter(prefix="/reports", tags=["reports"])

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
