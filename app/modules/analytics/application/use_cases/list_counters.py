from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.common.pagination.utils import pagination_offset
from app.modules.analytics.application.dto import CounterPageDto, CounterQuery
from app.modules.analytics.domain.entities import CounterFilter, MetricsOrder, MetricsWindow
from app.modules.analytics.domain.interfaces.repositories import DailyCounterRepository
from app.modules.analytics.domain.rules.metrics_query import COUNTER_SORT_KEYS, metrics_period


class ListCountersUseCase:
    """`admin_analytics_list_counters` (analytics.admin.yaml; BRQ-14 S4 step 3, 4.7 analytics
    counter). Roles: super_admin, admin, moderator.

    One page of the `analytics_daily_counters` rows of the period, filtered by name and platform,
    sorted by `day` or `count`. The range is checked first (`ANALYTICS_RANGE_INVALID`), then the
    sort key (`INVALID_SORT_KEY`), both before any read. Dimensions and counts only.
    """

    def __init__(self, counters: DailyCounterRepository) -> None:
        self._counters = counters

    async def execute(self, query: CounterQuery, request: BaseListRequest) -> CounterPageDto:
        period = metrics_period(query.first_day, query.last_day)
        if request.sort_key not in COUNTER_SORT_KEYS:
            raise InvalidSortKeyError(request.sort_key, list(COUNTER_SORT_KEYS))
        items, total = await self._counters.list_counters(
            CounterFilter(period=period, name=query.name, platform=query.platform),
            MetricsOrder(
                sort_key=request.sort_key,
                descending=request.sorting_method == SortingMethod.DESC,
            ),
            MetricsWindow(offset=pagination_offset(request), limit=request.limit),
        )
        return CounterPageDto(
            items=tuple(items),
            page_number=request.page_number,
            limit=request.limit,
            total_items=total,
        )
