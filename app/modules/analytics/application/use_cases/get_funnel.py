from app.modules.analytics.application.dto import FunnelQuery
from app.modules.analytics.domain.entities import Funnel, FunnelFilter
from app.modules.analytics.domain.interfaces.repositories import DailyCounterRepository
from app.modules.analytics.domain.rules.funnel import FUNNEL_COUNTERS, build_funnel
from app.modules.analytics.domain.rules.metrics_query import metrics_period


class GetFunnelUseCase:
    """`admin_analytics_get_funnel` (analytics.admin.yaml; BRQ-14 4.1, S4, R13, AC11, AC14).
    Roles: super_admin, admin, moderator.

    Sums of the daily counters `event_view` (as `view`), `join`, `confirm` and `attend` per
    Asia/Almaty day of the period and in total, filtered by platform, category and event type.
    The range is checked before any read. Reads only; counters, never people.
    """

    def __init__(self, counters: DailyCounterRepository) -> None:
        self._counters = counters

    async def execute(self, query: FunnelQuery) -> Funnel:
        period = metrics_period(query.first_day, query.last_day)
        sums = await self._counters.sum_by_day(
            FunnelFilter(
                period=period,
                platform=query.platform,
                category_id=query.category_id,
                event_type=query.event_type,
            ),
            FUNNEL_COUNTERS,
        )
        return build_funnel(period, sums)
