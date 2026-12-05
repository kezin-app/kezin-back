from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_actor
from app.common.authorization.entities import StaffPrincipal
from app.common.contracts.audit import AuditAccessInput
from app.modules.analytics.application.mappers.kz_count_csv_mapper import kz_count_csv
from app.modules.analytics.domain.interfaces.repositories import KzCountRepository, UnitOfWork
from app.modules.analytics.domain.rules.metrics_query import metrics_period

EXPORT_OBJECT_TYPE = "analytics_kz_user_counts"


class ExportKzUserCountsUseCase:
    """`admin_analytics_export_kz_user_counts` (analytics.admin.yaml; BRQ-13 S4 step 3, AC10,
    R11). Roles: super_admin, admin.

    Order: check the range (`ANALYTICS_RANGE_INVALID`), record the `csv_export` access entry
    through `AuditService.record_access` on the request session, read the daily rows from
    `first` to `last`, build the CSV (`date,count` only), commit. The entry and the export share
    one transaction: any failure after the entry rolls it back, so no entry exists for an export
    that was not produced. The entry holds the range and the row count, never a user identifier.
    """

    def __init__(
        self,
        counts: KzCountRepository,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
    ) -> None:
        self._counts = counts
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work

    async def execute(self, principal: StaffPrincipal, first: date, last: date) -> str:
        metrics_period(first, last)
        try:
            await self._audit.service.record_access(
                self._session,
                AuditAccessInput(
                    actor=await audit_actor(self._audit, principal),
                    access_kind="csv_export",
                    object_type=EXPORT_OBJECT_TYPE,
                    object_id=None,
                    reason=None,
                    details={"from": first.isoformat(), "to": last.isoformat()},
                ),
            )
            csv_text = kz_count_csv(await self._counts.list_daily(first, last))
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return csv_text
