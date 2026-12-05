import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.modules.app_configs.application.dto import UpdateMapConfigCommand
from app.modules.app_configs.domain.entities import AdminMapConfigRecord
from app.modules.app_configs.domain.interfaces.repositories import (
    AdminMapConfigRepository,
    UnitOfWork,
)
from app.modules.app_configs.domain.rules.map_config import (
    check_attribution_text,
    check_tile_url_template,
)

logger = logging.getLogger(__name__)

AUDIT_ACTION = "app_configs.map_config.updated"
AUDIT_MODULE = "app_configs"
AUDIT_OBJECT_TYPE = "map_config"


def _audited_values(record: AdminMapConfigRecord) -> dict[str, Any]:
    return {
        "tile_url_template": record.tile_url_template,
        "attribution_text": record.attribution_text,
        "attribution_url": record.attribution_url,
        "min_zoom": record.min_zoom,
        "max_zoom": record.max_zoom,
        # Decimal text as stored (`Numeric(9, 6)`): audit details refuse floats.
        "default_center": {
            "lat": str(record.default_center_lat),
            "lng": str(record.default_center_lng),
        },
    }


class UpdateMapConfigUseCase:
    """`admin_app_configs_update_map_config` (app_configs.admin.yaml; BRQ-14 S3.4, R7, AC7, AC8;
    BRQ-13 R6).

    Roles: super_admin, admin. Order: read the clock once, check the tile URL template
    (`APP_CONFIG_TILE_URL_INVALID`) and the attribution (`APP_CONFIG_ATTRIBUTION_REQUIRED`) before
    any lock, lock the single map row `FOR UPDATE`, write with `updated_by` = the staff id and
    `updated_at` = the clock read, audit `app_configs.map_config.updated` with before and after
    last, commit. An unchanged body is still written and audited. Any failure rolls the write
    back, the audit entry included. A missing map row is a defect (the seed guarantees it).
    """

    def __init__(
        self,
        map_config: AdminMapConfigRepository,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._map_config = map_config
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, command: UpdateMapConfigCommand
    ) -> AdminMapConfigRecord:
        now = self._clock()
        try:
            check_tile_url_template(command.tile_url_template)
            check_attribution_text(command.attribution_text)
            before = await self._map_config.lock()
            after = await self._map_config.update(
                tile_url_template=command.tile_url_template,
                attribution_text=command.attribution_text,
                attribution_url=command.attribution_url,
                min_zoom=command.min_zoom,
                max_zoom=command.max_zoom,
                default_center_lat=command.default_center_lat,
                default_center_lng=command.default_center_lng,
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
                details={"before": _audited_values(before), "after": _audited_values(after)},
            )
            await self._unit_of_work.commit()
        except BaseException:
            try:
                await self._unit_of_work.rollback()
            except Exception:
                # Logged, never raised: the caller sees the error that failed the write.
                logger.exception("app_configs_map_config_rollback_failed")
            raise
        return after
