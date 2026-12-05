"""Notifications implementation of the `StaffAlertService` port
(`app/common/contracts/staff_alerts.py`; story 20-12)."""

from collections.abc import Callable, Collection, Mapping
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import StaffRole
from app.common.contracts.staff_alerts import StaffAlertService
from app.common.events.outbox import EventOutbox
from app.modules.notifications.application.use_cases.send_staff_alert import (
    SendStaffAlertUseCase,
)
from app.modules.notifications.domain.interfaces.repositories import StaffAlertRepository


class NotificationsStaffAlertService(StaffAlertService):
    """Writing port (AD-3): works on the caller's `AsyncSession` and never commits.

    Runs `SendStaffAlertUseCase`: one idempotent alert row plus the e-mail job request, and the
    web-push job request for `case_deadline_80`. Raises nothing for a bad alert type or param
    (logged); database errors propagate and roll the caller back."""

    def __init__(
        self,
        *,
        staff_alerts_for: Callable[[AsyncSession], StaffAlertRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
        clock: Clock = utc_now,
    ) -> None:
        self._staff_alerts_for = staff_alerts_for
        self._outbox_for = outbox_for
        self._clock = clock

    async def send(
        self,
        session: AsyncSession,
        alert_type: str,
        roles: Collection[StaffRole],
        object_type: str | None,
        object_id: UUID | None,
        params: Mapping[str, str],
    ) -> None:
        await SendStaffAlertUseCase(
            self._staff_alerts_for(session), self._outbox_for(session), self._clock
        ).execute(alert_type, roles, object_type, object_id, params)
