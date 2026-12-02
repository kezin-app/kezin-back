from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Path, Query

from app.core.authentication import RestrictedSessionUserIdDep
from app.modules.requests.api.dependencies import (
    GetRequestSummaryUseCaseDep,
    GetRequestUseCaseDep,
    ListRequestsUseCaseDep,
    RequestListDep,
)
from app.modules.requests.api.schemas import (
    RequestDetailResponse,
    RequestGroup,
    RequestPageResponse,
    RequestSummaryResponse,
    RequestType,
)
from app.modules.requests.domain.enums import RequestType as RequestTypeValue

router = APIRouter(prefix="/requests", tags=["requests"])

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

# The three operations are allowed in a restricted session (`x-allow-restricted-session`).


@router.get(
    "",
    operation_id="requests_list_requests",
    response_model=RequestPageResponse,
    summary="List My requests",
)
async def requests_list_requests(
    user_id: RestrictedSessionUserIdDep,
    use_case: ListRequestsUseCaseDep,
    request: RequestListDep,
    group: Annotated[RequestGroup | None, Query()] = None,
    type: Annotated[RequestType | None, Query()] = None,  # noqa: A002
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> RequestPageResponse:
    """The caller's requests, newest first. Active = under_review. An empty list is 200.
    Sort keys `created_at` (default) and `updated_at`. Errors: INVALID_SORT_KEY (422).
    Trace: BRQ-02 S8.1, S8.2, S8.3, A17, R13, AC14; BRQ-05 R15, AC2; BRQ-11 S2.1, AC12, AC13."""
    return RequestPageResponse.from_dto(
        await use_case.execute(
            user_id,
            request,
            active=None if group is None else group is RequestGroup.ACTIVE,
            request_type=None if type is None else RequestTypeValue(type.value),
        )
    )


@router.get(
    "/summary",
    operation_id="requests_get_summary",
    response_model=RequestSummaryResponse,
    summary="Number of active requests",
)
async def requests_get_summary(
    user_id: RestrictedSessionUserIdDep,
    use_case: GetRequestSummaryUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> RequestSummaryResponse:
    """Trace: BRQ-02 S8.1, AC14."""
    return RequestSummaryResponse(active_count=await use_case.execute(user_id))


@router.get(
    "/{request_id}",
    operation_id="requests_get_request",
    response_model=RequestDetailResponse,
    summary="One request with its timeline and actions",
)
async def requests_get_request(
    request_id: Annotated[UUID, Path()],
    user_id: RestrictedSessionUserIdDep,
    use_case: GetRequestUseCaseDep,
    app_version: AppVersionHeader = None,
    client_platform: ClientPlatformHeader = None,
    accept_language: AcceptLanguageHeader = None,
) -> RequestDetailResponse:
    """Owner only; another user's or a purged id is REQUEST_NOT_FOUND (404), after which the
    client opens the list. Trace: BRQ-02 S8.4, A18, R13, AC14, AC15; BRQ-05 S2.3, AC15;
    BRQ-11 S2.2, S2.3, S4.2, A8; BRQ-10 A10, AC11, AC12."""
    return RequestDetailResponse.from_detail(await use_case.execute(user_id, request_id))
