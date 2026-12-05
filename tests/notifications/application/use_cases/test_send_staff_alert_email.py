import asyncio
import logging
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.notifications.application.use_cases.send_staff_alert_email import (
    SendStaffAlertEmailUseCase,
)
from app.modules.notifications.domain.entities import NewStaffAlert
from app.modules.notifications.domain.enums import StaffAlertType
from tests.notifications.application.use_cases._staff_doubles import (
    NOW,
    Accounts,
    Email,
    StaffAlerts,
    StaffCredentials,
    staff_state,
)

ADMIN, MODERATOR, DISABLED, NO_CREDENTIALS = (uuid4() for _ in range(4))


def _alert(alerts: StaffAlerts, **changes: object) -> UUID:
    values: dict[str, object] = {
        "id": uuid4(),
        "alert_type": StaffAlertType.CASE_OVERDUE,
        "roles": ("admin", "moderator"),
        "recipient_user_id": None,
        "object_type": "case",
        "object_id": uuid4(),
        "params": {"case_number": "2026-014"},
        "created_at": NOW,
    }
    values.update(changes)
    alert = NewStaffAlert(**values)  # type: ignore[arg-type]
    asyncio.run(alerts.insert(alert))
    return alert.id


def _use_case(alerts: StaffAlerts, email: Email) -> SendStaffAlertEmailUseCase:
    accounts = Accounts(
        staff={"admin": [ADMIN, DISABLED], "moderator": [MODERATOR, NO_CREDENTIALS]},
        languages={ADMIN: "en", MODERATOR: "kk"},
    )
    credentials = StaffCredentials(
        {
            ADMIN: staff_state("admin@example.com"),
            MODERATOR: staff_state("moderator@example.com", state="invited"),
            DISABLED: staff_state("disabled@example.com", state="disabled"),
        }
    )
    return SendStaffAlertEmailUseCase(alerts, accounts, credentials, email, lambda: NOW)  # type: ignore[arg-type]


def test_each_staff_member_with_a_role_gets_the_alert_in_their_language() -> None:
    alerts, email = StaffAlerts(), Email()
    alert_id = _alert(alerts)

    sent = asyncio.run(_use_case(alerts, email).execute(alert_id))

    assert sent == 2
    by_address = {message.to_address: message for message in email.sent}
    assert set(by_address) == {"admin@example.com", "moderator@example.com"}
    assert by_address["admin@example.com"].subject == "Case overdue"
    assert "2026-014" in by_address["admin@example.com"].body
    assert by_address["moderator@example.com"].subject != "Case overdue"
    assert alerts.email_sent[alert_id] == NOW


def test_an_addressed_alert_goes_to_its_recipient_only() -> None:
    alerts, email = StaffAlerts(), Email()
    alert_id = _alert(alerts, recipient_user_id=MODERATOR, roles=("super_admin",))

    assert asyncio.run(_use_case(alerts, email).execute(alert_id)) == 1
    assert [message.to_address for message in email.sent] == ["moderator@example.com"]


def test_an_alert_already_emailed_or_gone_sends_nothing() -> None:
    alerts, email = StaffAlerts(), Email()
    alert_id = _alert(alerts)
    alerts.email_sent[alert_id] = datetime(2026, 12, 4, tzinfo=UTC)
    use_case = _use_case(alerts, email)

    assert asyncio.run(use_case.execute(alert_id)) == 0
    assert asyncio.run(use_case.execute(uuid4())) == 0
    assert email.sent == []


def test_no_addressable_recipient_leaves_the_alert_unsent() -> None:
    alerts, email = StaffAlerts(), Email()
    alert_id = _alert(alerts, roles=("support",))

    assert asyncio.run(_use_case(alerts, email).execute(alert_id)) == 0
    assert alert_id not in alerts.email_sent


def test_one_failed_address_is_logged_without_the_address_and_the_rest_counts(
    caplog: pytest.LogCaptureFixture,
) -> None:
    alerts, email = StaffAlerts(), Email(failing={"moderator@example.com"})
    alert_id = _alert(alerts)

    with caplog.at_level(logging.INFO):
        sent = asyncio.run(_use_case(alerts, email).execute(alert_id))

    assert sent == 1
    assert alert_id in alerts.email_sent
    assert "staff_alert_email_failed" in caplog.text
    assert "@example.com" not in caplog.text


def test_every_address_failing_raises_for_a_retry_and_keeps_the_alert_unsent() -> None:
    alerts = StaffAlerts()
    email = Email(failing={"admin@example.com", "moderator@example.com"})
    alert_id = _alert(alerts)

    with pytest.raises(DependencyUnavailableError):
        asyncio.run(_use_case(alerts, email).execute(alert_id))
    assert alert_id not in alerts.email_sent


def test_an_alert_whose_text_cannot_render_is_logged_and_not_retried(
    caplog: pytest.LogCaptureFixture,
) -> None:
    alerts, email = StaffAlerts(), Email()
    alert_id = _alert(alerts, alert_type=StaffAlertType.DAILY_USERS_THRESHOLD, params={})

    with caplog.at_level(logging.ERROR):
        assert asyncio.run(_use_case(alerts, email).execute(alert_id)) == 0
    assert email.sent == []
    assert "staff_alert_email_text_failed" in caplog.text
