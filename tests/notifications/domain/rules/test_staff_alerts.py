from datetime import UTC, datetime
from uuid import uuid4

from app.modules.notifications.domain.enums import StaffAlertType
from app.modules.notifications.domain.rules.staff_alerts import (
    alert_roles,
    clean_alert_params,
    parse_alert_type,
    staff_alert_email_queueing_lock,
    staff_web_push_queueing_lock,
)


def test_the_alert_type_set_is_closed() -> None:
    assert parse_alert_type("case_deadline_80") is StaffAlertType.CASE_DEADLINE_80
    assert parse_alert_type("incident_registered") is StaffAlertType.INCIDENT_REGISTERED
    assert parse_alert_type("report_deadline") is None
    assert parse_alert_type("") is None


def test_roles_are_distinct_staff_roles_in_a_stable_order() -> None:
    assert alert_roles(["moderator", "super_admin", "moderator"]) == ("super_admin", "moderator")
    assert alert_roles(["admin", "user"]) is None
    assert alert_roles([]) == ()


def test_params_outside_the_whitelist_or_malformed_are_dropped_and_named() -> None:
    due = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)

    params, dropped = clean_alert_params(
        StaffAlertType.CASE_DEADLINE_80,
        {"case_number": " 2026-001 ", "due_at": due.isoformat(), "phone": "+77011234567"},
    )
    assert params == {"case_number": "2026-001", "due_at": due.isoformat()}
    assert dropped == ("phone",)

    params, dropped = clean_alert_params(
        StaffAlertType.DELETION_DUE_SOON, {"due_at": "2026-12-06", "due_on": "2026-12-06"}
    )
    assert params == {}
    assert dropped == ("due_at", "due_on")


def test_each_alert_has_one_email_and_one_web_push_lock() -> None:
    alert_id = uuid4()

    assert staff_alert_email_queueing_lock(alert_id) == (
        f"notifications.send_staff_alert_email:{alert_id}:1"
    )
    assert staff_web_push_queueing_lock(alert_id) == (
        f"notifications.send_staff_web_push:{alert_id}:1"
    )
