import asyncio
import logging
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.modules.notifications.application.use_cases.send_staff_alert import (
    SendStaffAlertUseCase,
)
from app.modules.notifications.domain.enums import StaffAlertType
from tests.notifications.application.use_cases._staff_doubles import NOW, Outbox, StaffAlerts

EMAIL_JOB = "notifications.send_staff_alert_email"
WEB_PUSH_JOB = "notifications.send_staff_web_push"
DUE = datetime(2026, 12, 7, 10, 0, tzinfo=UTC).isoformat()


def _use_case() -> tuple[SendStaffAlertUseCase, StaffAlerts, Outbox]:
    alerts, outbox = StaffAlerts(), Outbox()
    return SendStaffAlertUseCase(alerts, outbox, lambda: NOW), alerts, outbox  # type: ignore[arg-type]


def test_a_case_deadline_alert_is_stored_with_its_email_and_web_push_requests() -> None:
    use_case, alerts, outbox = _use_case()
    case_id = uuid4()

    alert_id = asyncio.run(
        use_case.execute(
            "case_deadline_80",
            ["moderator", "super_admin", "admin"],
            "case",
            case_id,
            {"case_number": "2026-001", "due_at": DUE},
        )
    )

    assert alert_id is not None
    stored = alerts.rows[alert_id]
    assert stored.alert_type is StaffAlertType.CASE_DEADLINE_80
    assert stored.roles == ("super_admin", "admin", "moderator")
    assert (stored.object_type, stored.object_id, stored.recipient_user_id) == (
        "case",
        case_id,
        None,
    )
    assert stored.params == {"case_number": "2026-001", "due_at": DUE}
    assert stored.created_at == NOW
    assert outbox.names() == [EMAIL_JOB, WEB_PUSH_JOB]
    assert all(job.args == {"alert_id": str(alert_id)} for job in outbox.jobs)
    assert outbox.jobs[0].queueing_lock == f"{EMAIL_JOB}:{alert_id}:1"


def test_other_alerts_request_the_email_only() -> None:
    use_case, _, outbox = _use_case()

    asyncio.run(use_case.execute("case_overdue", ["admin"], "case", uuid4(), {"case_number": "7"}))

    assert outbox.names() == [EMAIL_JOB]


def test_the_same_alert_for_the_same_object_is_stored_once() -> None:
    use_case, alerts, outbox = _use_case()
    case_id = uuid4()

    first = asyncio.run(use_case.execute("case_overdue", ["admin"], "case", case_id, {}))
    second = asyncio.run(use_case.execute("case_overdue", ["admin"], "case", case_id, {}))

    assert first is not None and second is None
    assert len(alerts.rows) == 1
    assert outbox.names() == [EMAIL_JOB]


def test_alerts_without_an_object_are_not_deduplicated() -> None:
    use_case, alerts, _ = _use_case()

    asyncio.run(
        use_case.execute("daily_users_threshold", ["admin"], None, None, {"user_count": "80000"})
    )
    asyncio.run(
        use_case.execute("daily_users_threshold", ["admin"], None, None, {"user_count": "80100"})
    )

    assert len(alerts.rows) == 2


@pytest.mark.parametrize(
    ("alert_type", "roles"),
    [("report_deadline", ["admin"]), ("case_overdue", ["admin", "user"]), ("case_overdue", [])],
)
def test_an_unknown_type_or_role_writes_nothing_and_is_logged_without_raising(
    alert_type: str, roles: list[str], caplog: pytest.LogCaptureFixture
) -> None:
    use_case, alerts, outbox = _use_case()

    with caplog.at_level(logging.ERROR):
        result = asyncio.run(use_case.execute(alert_type, roles, "case", uuid4(), {}))

    assert result is None
    assert alerts.rows == {} and outbox.jobs == []
    assert "staff_alert_rejected" in caplog.text


def test_a_param_outside_the_whitelist_is_dropped_and_its_value_never_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    use_case, alerts, _ = _use_case()

    with caplog.at_level(logging.WARNING):
        alert_id = asyncio.run(
            use_case.execute(
                "case_overdue",
                ["admin"],
                "case",
                uuid4(),
                {"case_number": "2026-002", "phone": "+77011234567"},
            )
        )

    assert alert_id is not None
    assert alerts.rows[alert_id].params == {"case_number": "2026-002"}
    assert "keys=phone" in caplog.text
    assert "+77011234567" not in caplog.text
