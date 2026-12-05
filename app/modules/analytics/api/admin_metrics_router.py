from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query

from app.common.admin.paging import admin_paging
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.attendance_records import RecordingStatus
from app.common.pagination.schemas import PaginationParams, SortingMethod
from app.common.responses.event_ref import EventType
from app.core.authentication import require_staff_roles
from app.modules.analytics.api.dependencies import (
    ListEventMetricsUseCaseDep,
    ListWeeklyMetricsUseCaseDep,
)
from app.modules.analytics.api.schemas import (
    AdminAnalyticsEventMetricPageResponse,
    AdminAnalyticsWeeklyMetricPageResponse,
)
from app.modules.analytics.application.dto import EventMetricsQuery, MetricsListRequest
from app.modules.analytics.domain.enums import EventType as MetricEventType
from app.modules.analytics.domain.enums import MetricRecordingStatus

router = APIRouter(prefix="/admin/analytics/metrics", tags=["admin_analytics"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
MetricsReaderDep = Annotated[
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
WeeklyListParams = Annotated[PaginationParams, Depends(admin_paging("week_start"))]
EventListParams = Annotated[PaginationParams, Depends(admin_paging("start_at"))]


def _list_request(params: PaginationParams) -> MetricsListRequest:
    return MetricsListRequest(
        page_number=params.page_number,
        limit=params.limit,
        sort_key=params.sort_key,
        descending=params.sorting_method == SortingMethod.DESC,
    )


@router.get(
    "/weekly",
    operation_id="admin_analytics_list_weekly_metrics",
    response_model=AdminAnalyticsWeeklyMetricPageResponse,
    summary="Weekly Attended Participations by week.",
)
async def admin_analytics_list_weekly_metrics(
    _staff: MetricsReaderDep,
    params: WeeklyListParams,
    use_case: ListWeeklyMetricsUseCaseDep,
    first_day: FromQuery,
    last_day: ToQuery,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAnalyticsWeeklyMetricPageResponse:
    """Weeks whose Monday (Asia/Almaty) falls in the period, with `last_recalculated_at`; no
    weeks in range is an empty list (A23). Sort keys: `week_start` (default).
    Errors: INVALID_SORT_KEY (422), ANALYTICS_RANGE_INVALID (422), FORBIDDEN (403).
    Roles: super_admin, admin, moderator."""
    page = await use_case.execute(first_day, last_day, _list_request(params))
    return AdminAnalyticsWeeklyMetricPageResponse.from_dto(page)


@router.get(
    "/events",
    operation_id="admin_analytics_list_event_metrics",
    response_model=AdminAnalyticsEventMetricPageResponse,
    summary="Attendance Rate and Fill Rate per event.",
)
async def admin_analytics_list_event_metrics(
    _staff: MetricsReaderDep,
    params: EventListParams,
    use_case: ListEventMetricsUseCaseDep,
    first_day: FromQuery,
    last_day: ToQuery,
    event_type: EventType | None = None,
    category_id: UUID | None = None,
    recording_status: RecordingStatus | None = None,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAnalyticsEventMetricPageResponse:
    """One row per non-cancelled event that started in the period; a null rate is "n/a". The
    event id is the only identifier (R14). Sort keys: `start_at` (default),
    `attendance_rate_percent`, `fill_rate_percent`.
    Errors: INVALID_SORT_KEY (422), ANALYTICS_RANGE_INVALID (422), FORBIDDEN (403).
    Roles: super_admin, admin, moderator."""
    query = EventMetricsQuery(
        first_day=first_day,
        last_day=last_day,
        event_type=MetricEventType(event_type.value) if event_type else None,
        category_id=category_id,
        recording_status=(
            MetricRecordingStatus(recording_status.value) if recording_status else None
        ),
    )
    page = await use_case.execute(query, _list_request(params))
    return AdminAnalyticsEventMetricPageResponse.from_dto(page)
