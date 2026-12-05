import asyncio
from typing import cast
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.staff_alerts import StaffAlertService
from app.modules.notifications.public.staff_alert_service import NotificationsStaffAlertService
from tests.notifications.application.use_cases._staff_doubles import NOW, Outbox, StaffAlerts

SESSION = cast(AsyncSession, object())


def test_the_service_writes_on_the_callers_session_and_returns_nothing() -> None:
    alerts, outbox = StaffAlerts(), Outbox()
    sessions: list[object] = []

    def alerts_for(session: AsyncSession) -> StaffAlerts:
        sessions.append(session)
        return alerts

    service: StaffAlertService = NotificationsStaffAlertService(
        staff_alerts_for=alerts_for,  # type: ignore[arg-type]
        outbox_for=lambda _session: outbox,  # type: ignore[arg-type,return-value]
        clock=lambda: NOW,
    )

    result = asyncio.run(
        service.send(SESSION, "case_overdue", ["admin"], "case", uuid4(), {"case_number": "1"})
    )
    asyncio.run(service.send(SESSION, "unknown_alert", ["admin"], None, None, {}))

    assert result is None
    assert sessions == [SESSION, SESSION]
    assert len(alerts.rows) == 1
