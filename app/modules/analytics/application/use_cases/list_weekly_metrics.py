from datetime import date

from app.modules.analytics.application.dto import MetricsListRequest, WeeklyMetricPageDto
from app.modules.analytics.application.operations.collect_weekly_metrics_operation import (
    collect_weekly_metrics,
)
from app.modules.analytics.domain.entities import MetricsOrder, MetricsWindow
from app.modules.analytics.domain.interfaces.repositories import (
    MetricsStateRepository,
    WeeklyMetricRepository,
)


class ListWeeklyMetricsUseCase:
    """`admin_analytics_list_weekly_metrics` (analytics.admin.yaml; BRQ-13 S8 steps 1-4, R14,
    A23, AC15, AC17, AC18; BRQ-06 R7). Roles: super_admin, admin, moderator. Reads only: the
    weeks whose Monday falls in the period and `last_recalculated_at`; no weeks is an empty list.
    """

    def __init__(
        self, weekly_metrics: WeeklyMetricRepository, metrics_state: MetricsStateRepository
    ) -> None:
        self._weekly_metrics = weekly_metrics
        self._metrics_state = metrics_state

    async def execute(
        self, first_day: date, last_day: date, request: MetricsListRequest
    ) -> WeeklyMetricPageDto:
        weeks, total = await collect_weekly_metrics(
            self._weekly_metrics,
            first_day,
            last_day,
            MetricsOrder(sort_key=request.sort_key, descending=request.descending),
            MetricsWindow(offset=(request.page_number - 1) * request.limit, limit=request.limit),
        )
        return WeeklyMetricPageDto(
            items=tuple(weeks),
            last_recalculated_at=await self._metrics_state.get_last_recalculated_at(),
            page_number=request.page_number,
            limit=request.limit,
            total_items=total,
        )
