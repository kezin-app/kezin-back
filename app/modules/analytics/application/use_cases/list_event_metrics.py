from app.common.contracts.catalogs import CatalogReader
from app.modules.analytics.application.dto import (
    EventMetricPageDto,
    EventMetricsQuery,
    MetricsListRequest,
)
from app.modules.analytics.application.operations.collect_event_metrics_operation import (
    collect_event_metrics,
)
from app.modules.analytics.domain.entities import MetricsOrder, MetricsWindow
from app.modules.analytics.domain.interfaces.repositories import (
    EventMetricRepository,
    MetricsStateRepository,
)


class ListEventMetricsUseCase:
    """`admin_analytics_list_event_metrics` (analytics.admin.yaml; BRQ-13 S8 steps 1-4, R14, A23,
    AC18, AC19; BRQ-06 R8, R9). Roles: super_admin, admin, moderator. Reads only: one row per
    non-cancelled event that started in the period, rates as stored (null = "n/a"), the category
    in the request language and `last_recalculated_at`; the event id is the only identifier.
    """

    def __init__(
        self,
        event_metrics: EventMetricRepository,
        metrics_state: MetricsStateRepository,
        catalogs: CatalogReader,
    ) -> None:
        self._event_metrics = event_metrics
        self._metrics_state = metrics_state
        self._catalogs = catalogs

    async def execute(
        self, query: EventMetricsQuery, request: MetricsListRequest
    ) -> EventMetricPageDto:
        items, total = await collect_event_metrics(
            self._event_metrics,
            self._catalogs,
            query,
            MetricsOrder(sort_key=request.sort_key, descending=request.descending),
            MetricsWindow(offset=(request.page_number - 1) * request.limit, limit=request.limit),
        )
        return EventMetricPageDto(
            items=tuple(items),
            last_recalculated_at=await self._metrics_state.get_last_recalculated_at(),
            page_number=request.page_number,
            limit=request.limit,
            total_items=total,
        )
