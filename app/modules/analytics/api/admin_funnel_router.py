from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.common.admin.paging import admin_paging
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.pagination.schemas import PaginationParams
from app.common.responses.event_ref import EventType
from app.core.authentication import require_staff_roles
from app.modules.analytics.api.dependencies import GetFunnelUseCaseDep, ListCountersUseCaseDep
from app.modules.analytics.api.schemas import (
    AdminAnalyticsCounterName,
    AdminAnalyticsCounterPageResponse,
    AdminAnalyticsFunnelResponse,
)
from app.modules.analytics.application.dto import CounterQuery, FunnelQuery
from app.modules.analytics.domain.enums import CounterName
from app.modules.analytics.domain.enums import EventType as CounterEventType
from app.modules.analytics.domain.rules.metrics_query import COUNTER_SORT_KEYS

router = APIRouter(prefix="/admin/analytics", tags=["admin_analytics"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
CountersReaderDep = Annotated[
    StaffPrincipal,
    Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN, StaffRole.MODERATOR)),
]
FromQuery = Annotated[date, Query(alias="from", description="First day (Asia/Almaty), inclusive.")]
ToQuery = Annotated[
    date,
    Query(
        alias="to",
        description="Last day (Asia/Almaty), inclusive; at most 400 days after `from`.",
    ),
]
PlatformQuery = Annotated[Literal["ios", "android", "web"] | None, Query()]
CounterListParams = Annotated[PaginationParams, Depends(admin_paging(COUNTER_SORT_KEYS[0]))]


@router.get(
    "/funnel",
    operation_id="admin_analytics_get_funnel",
    response_model=AdminAnalyticsFunnelResponse,
    summary="The view → join → confirm → attend funnel from daily counters.",
)
async def admin_analytics_get_funnel(
    _staff: CountersReaderDep,
    use_case: GetFunnelUseCaseDep,
    first_day: FromQuery,
    last_day: ToQuery,
    platform: PlatformQuery = None,
    category_id: UUID | None = None,
    event_type: EventType | None = None,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAnalyticsFunnelResponse:
    """Sums of the daily counters `event_view`, `join`, `confirm` and `attend` in the period
    (attend = participant Attendance Records only, R13, AC14), per day and in total, with
    optional platform / category / event type filters. Counters, not people.
    Errors: ANALYTICS_RANGE_INVALID (422), FORBIDDEN (403).
    Roles: super_admin, admin, moderator."""
    funnel = await use_case.execute(
        FunnelQuery(
            first_day=first_day,
            last_day=last_day,
            platform=platform,
            category_id=category_id,
            event_type=CounterEventType(event_type.value) if event_type else None,
        )
    )
    return AdminAnalyticsFunnelResponse.from_entity(funnel)


@router.get(
    "/counters",
    operation_id="admin_analytics_list_counters",
    response_model=AdminAnalyticsCounterPageResponse,
    summary="Daily anonymous counters.",
)
async def admin_analytics_list_counters(
    _staff: CountersReaderDep,
    params: CounterListParams,
    use_case: ListCountersUseCaseDep,
    first_day: FromQuery,
    last_day: ToQuery,
    name: AdminAnalyticsCounterName | None = None,
    platform: PlatformQuery = None,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAnalyticsCounterPageResponse:
    """Rows of `analytics_daily_counters` (day, event name, platform, app version, screen,
    category, event type, count). Sort keys: `day` (default), `count`.
    Errors: INVALID_SORT_KEY (422), ANALYTICS_RANGE_INVALID (422), FORBIDDEN (403).
    Roles: super_admin, admin, moderator."""
    page = await use_case.execute(
        CounterQuery(
            first_day=first_day,
            last_day=last_day,
            name=CounterName(name.value) if name else None,
            platform=platform,
        ),
        params,
    )
    return AdminAnalyticsCounterPageResponse.from_dto(page)
