from datetime import date

from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.common.pagination.utils import pagination_offset
from app.modules.analytics.application.dto import KzDailyCountPage
from app.modules.analytics.domain.interfaces.repositories import KzCountRepository
from app.modules.analytics.domain.rules.kz_counts import DAILY_COUNT_SORT_KEY
from app.modules.analytics.domain.rules.metrics_query import metrics_period


class ListKzUserCountsUseCase:
    """`admin_analytics_list_kz_user_counts` (analytics.admin.yaml; BRQ-13 S4 step 1, 4.7
    dailyActiveCount, R9). Roles: super_admin, admin.

    The daily rows from `first` to `last` inclusive, one page, ordered by `day` (the only sort
    key). The range is checked first (`ANALYTICS_RANGE_INVALID`), then the sort key
    (`INVALID_SORT_KEY`). Reads only; days and numbers, no identifier.
    """

    def __init__(self, counts: KzCountRepository) -> None:
        self._counts = counts

    async def execute(self, first: date, last: date, request: BaseListRequest) -> KzDailyCountPage:
        metrics_period(first, last)
        if request.sort_key != DAILY_COUNT_SORT_KEY:
            raise InvalidSortKeyError(request.sort_key, [DAILY_COUNT_SORT_KEY])
        items = await self._counts.list_daily_page(
            first,
            last,
            newest_first=request.sorting_method == SortingMethod.DESC,
            offset=pagination_offset(request),
            limit=request.limit,
        )
        return KzDailyCountPage(
            items=items,
            page_number=request.page_number,
            limit=request.limit,
            total_items=await self._counts.count_daily(first, last),
        )
