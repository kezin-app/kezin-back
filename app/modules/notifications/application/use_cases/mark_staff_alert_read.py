from dataclasses import replace
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.modules.notifications.application.dto import StaffAlertDto
from app.modules.notifications.application.mappers.staff_alert_mapper import to_staff_alert_dto
from app.modules.notifications.domain.exceptions import StaffAlertNotFoundError
from app.modules.notifications.domain.interfaces.repositories import (
    StaffAlertInboxRepository,
    UnitOfWork,
)
from app.modules.notifications.domain.rules.staff_alerts import (
    LISTED_ALERT_TYPES,
    STAFF_ALERT_AUDIT_ACTION,
    STAFF_ALERT_AUDIT_OBJECT_TYPE,
)


class MarkStaffAlertReadUseCase:
    """`admin_notifications_mark_staff_alert_read` (notifications.admin.yaml; BRQ-13 A2, R6).

    Read state is per staff member. An id that is not an alert addressed to the caller (by name
    or by role) of a listed type is `ADMIN_STAFF_ALERT_NOT_FOUND`. Idempotent: an alert already
    read keeps its first `read_at` and writes nothing. The first read writes the member's read
    row and the audit entry (`AuditService.record_action`, last) in one transaction; a
    concurrent first read that lost the race records nothing. Returns the
    alert rendered for `language`; an alert whose text cannot be rendered fails before
    anything is written."""

    def __init__(
        self,
        inbox: StaffAlertInboxRepository,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._inbox = inbox
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, alert_id: UUID, language: str
    ) -> StaffAlertDto:
        role = principal.role.value
        try:
            item = await self._inbox.get_visible(
                principal.user_id, role, alert_id, alert_types=LISTED_ALERT_TYPES
            )
            if item is None:
                raise StaffAlertNotFoundError()
            # Rendered before any write: an alert that cannot be shown is not marked either.
            dto = to_staff_alert_dto(item, language)
            if item.read_at is None:
                read_at, first = await self._inbox.mark_read(
                    alert_id, principal.user_id, now=self._clock()
                )
                if first:
                    await audit_write(
                        self._audit,
                        self._session,
                        principal,
                        action=STAFF_ALERT_AUDIT_ACTION,
                        module="notifications",
                        object_type=STAFF_ALERT_AUDIT_OBJECT_TYPE,
                        object_id=alert_id,
                        details={"alert_type": item.alert_type.value},
                    )
                await self._unit_of_work.commit()
                dto = replace(dto, item=replace(dto.item, read_at=read_at))
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return dto
