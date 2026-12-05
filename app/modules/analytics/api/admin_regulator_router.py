from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Response

from app.common.admin.paging import admin_paging
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.pagination.schemas import PaginationParams
from app.core.authentication import require_staff_roles
from app.modules.analytics.api.dependencies import (
    ExportKzUserCountsUseCaseDep,
    GetKzUserCountSummaryUseCaseDep,
    ListKzUserCountsUseCaseDep,
)
from app.modules.analytics.api.schemas import (
    AdminAnalyticsKzDailyCountPageResponse,
    AdminAnalyticsKzUserCountSummaryResponse,
)
from app.modules.analytics.domain.rules.kz_counts import DAILY_COUNT_SORT_KEY

router = APIRouter(prefix="/admin/analytics/kz-user-counts", tags=["admin_analytics"])

AcceptLanguageHeader = Annotated[
    str | None,
    Header(
        alias="Accept-Language",
        description="Response language for system strings (en, kk, ru). Unsupported or missing → ru.",
    ),
]
RegulatorReaderDep = Annotated[
    StaffPrincipal, Depends(require_staff_roles(StaffRole.SUPER_ADMIN, StaffRole.ADMIN))
]
FromQuery = Annotated[date, Query(alias="from", description="First day (Asia/Almaty), inclusive.")]
ToQuery = Annotated[
    date,
    Query(
        alias="to",
        description="Last day (Asia/Almaty), inclusive; at most 400 days after `from`.",
    ),
]
DailyCountListParams = Annotated[PaginationParams, Depends(admin_paging(DAILY_COUNT_SORT_KEY))]


class CsvResponse(Response):
    media_type = "text/csv"


CSV_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "description": "CSV file.",
        "content": {"text/csv": {"schema": {"type": "string"}}},
    }
}


@router.get(
    "/summary",
    operation_id="admin_analytics_get_kz_user_count_summary",
    response_model=AdminAnalyticsKzUserCountSummaryResponse,
    summary="Regulator dashboard of users from Kazakhstan.",
)
async def admin_analytics_get_kz_user_count_summary(
    staff: RegulatorReaderDep,
    use_case: GetKzUserCountSummaryUseCaseDep,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAnalyticsKzUserCountSummaryResponse:
    """Average daily users for the last calendar month (= mean of its daily counts, AC10),
    average monthly users over the last 6 complete calendar months, the latest daily count, the
    method version, the 80 000 early-warning state (A13) and the guest estimate labelled as an
    estimate (R9). Roles: super_admin, admin. Errors: FORBIDDEN (403).
    Trace: BRQ-13 S4 step 2, R9, A13, AC10; BRQ-14 R12."""
    return AdminAnalyticsKzUserCountSummaryResponse.from_dto(await use_case.execute())


@router.get(
    "",
    operation_id="admin_analytics_list_kz_user_counts",
    response_model=AdminAnalyticsKzDailyCountPageResponse,
    summary="Daily counts of users from Kazakhstan.",
)
async def admin_analytics_list_kz_user_counts(
    staff: RegulatorReaderDep,
    use_case: ListKzUserCountsUseCaseDep,
    params: DailyCountListParams,
    from_: FromQuery,
    to: ToQuery,
    accept_language: AcceptLanguageHeader = None,
) -> AdminAnalyticsKzDailyCountPageResponse:
    """One row per day from the 00:15 Asia/Almaty job. Sort keys: `day` (default).
    Roles: super_admin, admin. Errors: INVALID_SORT_KEY (422), ANALYTICS_RANGE_INVALID (422),
    FORBIDDEN (403). Trace: BRQ-13 S4 step 1, 4.7 dailyActiveCount, R9."""
    return AdminAnalyticsKzDailyCountPageResponse.from_dto(
        await use_case.execute(from_, to, params)
    )


@router.get(
    "/export",
    operation_id="admin_analytics_export_kz_user_counts",
    response_class=CsvResponse,
    responses=CSV_RESPONSES,
    summary="Export the user counts as CSV for a regulator.",
)
async def admin_analytics_export_kz_user_counts(
    staff: RegulatorReaderDep,
    use_case: ExportKzUserCountsUseCaseDep,
    from_: FromQuery,
    to: ToQuery,
    accept_language: AcceptLanguageHeader = None,
) -> CsvResponse:
    """Columns `date,count` only (AC10), for the requested range; the export writes a
    `csv_export` access entry in its transaction. Roles: super_admin, admin.
    Errors: ANALYTICS_RANGE_INVALID (422), FORBIDDEN (403). Trace: BRQ-13 S4 step 3, AC10, R11."""
    csv_text = await use_case.execute(staff, from_, to)
    return CsvResponse(
        content=csv_text,
        headers={
            "Content-Disposition": (
                f'attachment; filename="kz-user-counts-{from_.isoformat()}-{to.isoformat()}.csv"'
            )
        },
    )
