import asyncio
from uuid import uuid4

from app.modules.notifications.application.use_cases.alert_emergency_activity import (
    AlertEmergencyActivityUseCase,
)
from app.modules.notifications.domain.enums import StaffAlertType
from tests.notifications.application.use_cases._staff_doubles import (
    NOW,
    Accounts,
    Outbox,
    StaffAlerts,
    StaffCredentials,
    staff_state,
)


def test_every_other_non_emergency_super_admin_gets_one_alert_with_its_email() -> None:
    founder, second, emergency, disabled, actor, no_credentials = (uuid4() for _ in range(6))
    accounts = Accounts(
        staff={"super_admin": [founder, second, emergency, disabled, actor, no_credentials]}
    )
    credentials = StaffCredentials(
        {
            founder: staff_state("founder@example.com"),
            second: staff_state("second@example.com", state="locked"),
            emergency: staff_state("break-glass@example.com", emergency=True),
            disabled: staff_state("gone@example.com", state="disabled"),
            actor: staff_state("actor@example.com", emergency=True),
        }
    )
    alerts, outbox = StaffAlerts(), Outbox()
    entry_id = uuid4()
    use_case = AlertEmergencyActivityUseCase(
        alerts,
        outbox,
        accounts,
        credentials,
        lambda: NOW,  # type: ignore[arg-type]
    )

    written = asyncio.run(use_case.execute(entry_id, actor))

    assert written == 2
    rows = sorted(alerts.rows.values(), key=lambda row: str(row.recipient_user_id))
    assert {row.recipient_user_id for row in rows} == {founder, second}
    for row in rows:
        assert row.alert_type is StaffAlertType.EMERGENCY_ADMIN_ACTIVITY
        assert (row.roles, row.object_type, row.object_id, row.params) == (
            ("super_admin",),
            "audit_entry",
            entry_id,
            {},
        )
    assert outbox.names() == ["notifications.send_staff_alert_email"] * 2

    again = asyncio.run(use_case.execute(entry_id, actor))
    assert again == 0 and len(alerts.rows) == 2


def test_no_other_super_admin_writes_nothing() -> None:
    actor = uuid4()
    alerts = StaffAlerts()
    use_case = AlertEmergencyActivityUseCase(
        alerts,  # type: ignore[arg-type]
        Outbox(),  # type: ignore[arg-type]
        Accounts(staff={"super_admin": [actor]}),  # type: ignore[arg-type]
        StaffCredentials({}),  # type: ignore[arg-type]
        lambda: NOW,
    )

    assert asyncio.run(use_case.execute(uuid4(), actor)) == 0
    assert alerts.rows == {}
