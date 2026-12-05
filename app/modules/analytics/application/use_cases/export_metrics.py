from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_actor
from app.common.authorization.entities import StaffPrincipal
from app.common.contracts.audit import AuditAccessInput
from app.common.contracts.catalogs import CatalogReader
from app.modules.analytics.application.dto import EventMetricsQuery
from app.modules.analytics.application.mappers.metrics_csv_mapper import (
    event_metrics_csv,
    weekly_metrics_csv,
)
from app.modules.analytics.application.operations.collect_event_metrics_operation import (
    collect_event_metrics,
)
from app.modules.analytics.application.operations.collect_weekly_metrics_operation import (
    collect_weekly_metrics,
)
from app.modules.analytics.domain.entities import MetricsOrder, MetricsWindow
from app.modules.analytics.domain.enums import MetricsExportBlock
from app.modules.analytics.domain.interfaces.repositories import (
    EventMetricRepository,
    UnitOfWork,
    WeeklyMetricRepository,
)
from app.modules.analytics.domain.rules.metrics_query import metrics_period

ACCESS_OBJECT_TYPE: Final = "analytics_metrics"
WEEKLY_ORDER: Final = MetricsOrder(sort_key="week_start", descending=True)
EVENT_ORDER: Final = MetricsOrder(sort_key="start_at", descending=True)


class ExportMetricsUseCase:
    """`admin_analytics_export_metrics` (analytics.admin.yaml; BRQ-13 S8 step 5, R11, R14, AC19).
    Roles: super_admin, admin.

    Order: check the period (`ANALYTICS_RANGE_INVALID`, nothing written), record the `csv_export`
    access entry on the request session, read every row of the block through the same query as
    the screen (`MetricsWindow()`, the screen's default order, newest first), build the CSV, then
    commit. Any failure after the entry rolls it back with the export: an export that did not
    happen is not logged as one. No lock; the clock is not read here (the audit port reads it).
    The `weekly` block has no filters, as on the screen; `events` takes the type and category.
    """

    def __init__(
        self,
        weekly_metrics: WeeklyMetricRepository,
        event_metrics: EventMetricRepository,
        catalogs: CatalogReader,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
    ) -> None:
        self._weekly_metrics = weekly_metrics
        self._event_metrics = event_metrics
        self._catalogs = catalogs
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work

    async def execute(
        self, principal: StaffPrincipal, block: MetricsExportBlock, query: EventMetricsQuery
    ) -> str:
        metrics_period(query.first_day, query.last_day)
        try:
            await self._record_access(principal, block, query)
            text = await self._export(block, query)
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return text

    async def _record_access(
        self, principal: StaffPrincipal, block: MetricsExportBlock, query: EventMetricsQuery
    ) -> None:
        await self._audit.service.record_access(
            self._session,
            AuditAccessInput(
                actor=await audit_actor(self._audit, principal),
                access_kind="csv_export",
                object_type=ACCESS_OBJECT_TYPE,
                object_id=None,
                reason=block.value,
                details=_access_details(block, query),
            ),
        )

    async def _export(self, block: MetricsExportBlock, query: EventMetricsQuery) -> str:
        if block is MetricsExportBlock.WEEKLY:
            weeks, _ = await collect_weekly_metrics(
                self._weekly_metrics, query.first_day, query.last_day, WEEKLY_ORDER, MetricsWindow()
            )
            return weekly_metrics_csv(weeks)
        items, _ = await collect_event_metrics(
            self._event_metrics, self._catalogs, query, EVENT_ORDER, MetricsWindow()
        )
        return event_metrics_csv(items)


def _access_details(block: MetricsExportBlock, query: EventMetricsQuery) -> dict[str, Any]:
    details: dict[str, Any] = {
        "block": block.value,
        "from": query.first_day.isoformat(),
        "to": query.last_day.isoformat(),
    }
    if block is MetricsExportBlock.EVENTS:
        details["event_type"] = query.event_type.value if query.event_type else None
        details["category_id"] = str(query.category_id) if query.category_id else None
    return details
