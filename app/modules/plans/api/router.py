from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query

from app.common.localization.service import get_locale
from app.common.pagination.schemas import SortingMethod
from app.core.authentication import CurrentUserIdDep
from app.modules.plans.api.dependencies import GetBadgeUseCaseDep, ListMyEventsUseCaseDep
from app.modules.plans.api.schemas import PlanBadgeResponse, PlanItemPageResponse
from app.modules.plans.application.dto import MyEventsQuery
from app.modules.plans.domain.enums import PlanSection

# The two plans operations: `plans_list_my_events` (story 18-4) and `plans_get_badge` (story
# 18-7); the router is mounted in `app/main.py` from story 18-1.
router = APIRouter(tags=["plans"])

PageNumberQuery = Annotated[int, Query(ge=1)]
LimitQuery = Annotated[int, Query(ge=1, le=100)]
SortKeyQuery = Annotated[
    str, Query(min_length=1, description="Allowed values: start_at. Default start_at.")
]
SortingMethodQuery = Annotated[
    SortingMethod | None,
    Query(description="Default: asc for upcoming, desc for past (D-18)."),
]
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
    "/plans",
    operation_id="plans_list_my_events",
    response_model=PlanItemPageResponse,
    summary="List My events (upcoming or past)",
)
async def plans_list_my_events(
    section: PlanSection,
    user_id: CurrentUserIdDep,
    use_case: ListMyEventsUseCaseDep,
    page_number: PageNumberQuery = 1,
    limit: LimitQuery = 20,
    sorting_method: SortingMethodQuery = None,
    sort_key: SortKeyQuery = "start_at",
    accept_language: AcceptLanguageHeader = None,
    client_platform: ClientPlatformHeader = None,
    app_version: AppVersionHeader = None,
) -> PlanItemPageResponse:
    """My events of the caller, one section per call, sorted by start time. Errors:
    INVALID_SORT_KEY (422). Trace: BRQ-08 S1 steps 1-4, A2, A3, A10, R1, R2, R5, AC1, AC2, AC3,
    AC10, AC12, AC13; BRQ-12 S6."""
    query = MyEventsQuery(
        section=section,
        page_number=page_number,
        limit=limit,
        sort_key=sort_key,
        sorting_method=sorting_method,
    )
    return PlanItemPageResponse.from_dto(await use_case.execute(user_id, query, get_locale()))


@router.get(
    "/plans/badge",
    operation_id="plans_get_badge",
    response_model=PlanBadgeResponse,
    summary="Get the My events tab badge",
)
async def plans_get_badge(
    user_id: CurrentUserIdDep,
    use_case: GetBadgeUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
    client_platform: ClientPlatformHeader = None,
    app_version: AppVersionHeader = None,
) -> PlanBadgeResponse:
    """Total unread chat messages over the caller's chat-eligible events, blocked authors
    excluded by chats; the client shows "99+" above 99. Trace: BRQ-08 R7, AC12; BRQ-09 R4."""
    return PlanBadgeResponse.from_dto(await use_case.execute(user_id))
