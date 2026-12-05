import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.modules.app_configs.application.dto import UpdateAppParameterCommand
from app.modules.app_configs.domain.entities import AdminAppParameterRecord
from app.modules.app_configs.domain.exceptions import AppConfigKeyUnknownError
from app.modules.app_configs.domain.interfaces.repositories import (
    AdminAppParameterRepository,
    UnitOfWork,
)
from app.modules.app_configs.domain.rules.parameter_value import check_value_matches_type

logger = logging.getLogger(__name__)

AUDIT_ACTION = "app_configs.parameter.updated"
AUDIT_MODULE = "app_configs"
AUDIT_OBJECT_TYPE = "app_parameter"


def _audited_values(record: AdminAppParameterRecord) -> dict[str, Any]:
    return {"bool_value": record.bool_value, "int_value": record.int_value}


class UpdateParameterUseCase:
    """`admin_app_configs_update_parameter` (app_configs.admin.yaml; BRQ-04 S1.5, A14;
    BRQ-13 R3, R4, R6).

    Roles: super_admin, admin. Order: read the clock once, lock the parameter row `FOR UPDATE`
    (no row: `APP_CONFIG_KEY_UNKNOWN`), check that the body sets exactly the column of the stored
    `value_type` (`APP_CONFIG_VALUE_TYPE_MISMATCH`), write the value with `updated_by` = the
    staff id and `updated_at` = the clock read, audit `app_configs.parameter.updated` with the
    request reason and before and after last, commit. The key, `value_type` and `description`
    never change. An unchanged value is still written and audited. Any failure rolls back, the
    lock and the audit entry included.
    """

    def __init__(
        self,
        parameters: AdminAppParameterRepository,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._parameters = parameters
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, key: str, command: UpdateAppParameterCommand
    ) -> AdminAppParameterRecord:
        now = self._clock()
        try:
            before = await self._parameters.lock(key)
            if before is None:
                raise AppConfigKeyUnknownError()
            check_value_matches_type(before.value_type, command.bool_value, command.int_value)
            after = await self._parameters.update(
                key,
                bool_value=command.bool_value,
                int_value=command.int_value,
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
                details={
                    "key": key,
                    "value_type": before.value_type,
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
                logger.exception("app_configs_parameter_rollback_failed")
            raise
        return after
