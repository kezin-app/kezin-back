import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.modules.app_configs.application.dto import UpdateMaintenanceWindowCommand
from app.modules.app_configs.domain.entities import AdminMaintenanceWindowRecord
from app.modules.app_configs.domain.interfaces.repositories import (
    AdminMaintenanceWindowRepository,
    UnitOfWork,
)
from app.modules.app_configs.domain.rules.maintenance_window import check_maintenance_window

logger = logging.getLogger(__name__)

AUDIT_ACTION = "app_configs.maintenance_window.updated"
AUDIT_MODULE = "app_configs"
AUDIT_OBJECT_TYPE = "maintenance_window"


def _utc(value: datetime | None) -> datetime | None:
    return None if value is None else value.astimezone(UTC)


def _utc_text(value: datetime | None) -> str | None:
    utc = _utc(value)
    return None if utc is None else utc.isoformat()


def _audited_values(record: AdminMaintenanceWindowRecord) -> dict[str, Any]:
    return {"starts_at": _utc_text(record.starts_at), "ends_at": _utc_text(record.ends_at)}


class UpdateMaintenanceUseCase:
    """`admin_app_configs_update_maintenance` (app_configs.admin.yaml; BRQ-01 S9 step 5, R19;
    BRQ-13 R6; PRD NFR-05; CA-1).

    Roles: super_admin, admin. Order: read the clock once, check the window
    (`APP_CONFIG_MAINTENANCE_WINDOW_INVALID`; both times null clears it) before any lock, lock
    the single maintenance row `FOR UPDATE`, write the times in UTC with `updated_by` = the staff
    id and `updated_at` = the clock read, audit `app_configs.maintenance_window.updated` with the
    request reason and before and after last, commit. An unchanged body (the same window, or
    clearing an empty one) is still written and audited. The server has no cache, so the next
    `app_configs_get_config` response carries the change; clients see it within the 5-minute
    client cache. Any failure rolls back, the audit entry included. A missing row is a defect
    (the seed guarantees it).
    """

    def __init__(
        self,
        maintenance: AdminMaintenanceWindowRepository,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._maintenance = maintenance
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, command: UpdateMaintenanceWindowCommand
    ) -> AdminMaintenanceWindowRecord:
        now = self._clock()
        try:
            check_maintenance_window(command.starts_at, command.ends_at, now)
            before = await self._maintenance.lock()
            after = await self._maintenance.update(
                starts_at=_utc(command.starts_at),
                ends_at=_utc(command.ends_at),
                staff_id=principal.user_id,
                now=now,
            )
            await audit_write(
                self._audit,
                self._session,
                principal,
                action=AUDIT_ACTION,
                module=AUDIT_MODULE,
                object_type=AUDIT_OBJECT_TYPE,
                object_id=None,
                reason=command.reason,
                details={"before": _audited_values(before), "after": _audited_values(after)},
            )
            await self._unit_of_work.commit()
        except BaseException:
            try:
                await self._unit_of_work.rollback()
            except Exception:
                # Logged, never raised: the caller sees the error that failed the write.
                logger.exception("app_configs_maintenance_window_rollback_failed")
            raise
        return after
