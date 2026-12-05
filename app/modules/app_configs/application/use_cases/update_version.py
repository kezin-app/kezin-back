import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.modules.app_configs.application.dto import UpdateAppVersionCommand
from app.modules.app_configs.domain.entities import AdminAppVersionRecord
from app.modules.app_configs.domain.interfaces.repositories import (
    AdminAppVersionRepository,
    UnitOfWork,
)
from app.modules.app_configs.domain.rules.version_order import check_version_order

logger = logging.getLogger(__name__)

AUDIT_ACTION = "app_configs.version.updated"
AUDIT_MODULE = "app_configs"
AUDIT_OBJECT_TYPE = "app_version"


def _audited_values(record: AdminAppVersionRecord) -> dict[str, Any]:
    return {
        "latest_version": record.latest_version,
        "minimum_version": record.minimum_version,
        "store_url": record.store_url,
    }


class UpdateVersionUseCase:
    """`admin_app_configs_update_version` (app_configs.admin.yaml; BRQ-01 S9, S9.3, R15;
    BRQ-13 R6).

    Roles: super_admin, admin. Order: read the clock once, check
    `minimum_version <= latest_version` (numeric semver; `APP_CONFIG_VERSION_ORDER_INVALID`) before
    any lock, lock the platform row `FOR UPDATE`, write with `updated_by` = the staff id and `updated_at` = the clock read, audit
    `app_configs.version.updated` with before and after last, commit. An unchanged body is still
    written and audited (a staff save is an action). Any failure rolls the write back, the audit
    entry included. A missing platform row is a defect (the seed guarantees the three rows).
    """

    def __init__(
        self,
        versions: AdminAppVersionRepository,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._versions = versions
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, platform: str, command: UpdateAppVersionCommand
    ) -> AdminAppVersionRecord:
        now = self._clock()
        try:
            check_version_order(command.latest_version, command.minimum_version)
            before = await self._versions.lock_version(platform)
            after = await self._versions.update_version(
                platform,
                latest_version=command.latest_version,
                minimum_version=command.minimum_version,
                store_url=command.store_url,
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
                details={
                    "platform": platform,
                    "before": _audited_values(before),
                    "after": _audited_values(after),
                },
            )
            await self._unit_of_work.commit()
        except BaseException:
            try:
                await self._unit_of_work.rollback()
            except Exception:
                # Logged, never raised: the caller sees the error that failed the write.
                logger.exception("app_configs_version_rollback_failed")
            raise
        return after
