import logging
from datetime import date
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.modules.app_configs.application.dto import UpdateCalendarDayCommand
from app.modules.app_configs.domain.entities import AdminCalendarDayRecord
from app.modules.app_configs.domain.interfaces.repositories import (
    AdminCalendarDayRepository,
    UnitOfWork,
)

logger = logging.getLogger(__name__)

AUDIT_ACTION = "app_configs.calendar_day.updated"
AUDIT_MODULE = "app_configs"
AUDIT_OBJECT_TYPE = "calendar_day"


def _audited_values(record: AdminCalendarDayRecord) -> dict[str, Any]:
    return {"is_working_day": record.is_working_day, "note": record.note}


class UpdateCalendarDayUseCase:
    """`admin_app_configs_update_calendar_day` (app_configs.admin.yaml; BRQ-13 R2, AC2, AC11,
    R6; BRQ-02 R7; D-29).

    Roles: super_admin, admin. Order: read the clock once, lock the day (and its row `FOR
    UPDATE` when it exists), insert or replace the row with `updated_by` = the staff id and
    `updated_at` = the clock read, audit `app_configs.calendar_day.updated` with the day and
    before (`None` for a new row) and after last, commit. A row equal to the Monday-Friday default
    is still stored. Deadlines already stored elsewhere are not recomputed (D-29); deadlines
    computed afterwards read the new row. The day lock also covers a day with no row yet, so two
    concurrent first saves of one day run one after the other: the second waits for the first to
    commit and audits the first one's row as `before`. Any failure rolls back, the lock and the
    audit entry included.
    """

    def __init__(
        self,
        calendar: AdminCalendarDayRepository,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._calendar = calendar
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, day: date, command: UpdateCalendarDayCommand
    ) -> AdminCalendarDayRecord:
        now = self._clock()
        try:
            before = await self._calendar.lock(day)
            after = await self._calendar.upsert(
                day,
                is_working_day=command.is_working_day,
                note=command.note,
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
                reason=None,
                details={
                    "day": day.isoformat(),
                    "before": None if before is None else _audited_values(before),
                    "after": _audited_values(after),
                },
            )
            await self._unit_of_work.commit()
        except BaseException:
            try:
                await self._unit_of_work.rollback()
            except Exception:
                # Logged, never raised: the caller sees the error that failed the write.
                logger.exception("app_configs_calendar_day_rollback_failed")
            raise
        return after
