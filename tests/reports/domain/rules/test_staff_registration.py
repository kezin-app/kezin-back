"""Rules of a staff-registered case (story 10-16; BRQ-13 4.3, §5; BRQ-11 A1; BRQ-01 A15)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest

from app.common.exceptions.base import ApplicationError
from app.modules.reports.domain.enums import CaseKind, Category, TargetType
from app.modules.reports.domain.rules.staff_registration import registered_received_at

NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
RECEIVED = NOW - timedelta(days=3)


def _call(**overrides: Any) -> datetime:
    values: dict[str, Any] = {
        "kind": CaseKind.GUEST_COMPLAINT,
        "reporter_email": "guest@example.test",
        "received_at": RECEIVED,
        "target_type": TargetType.EVENT,
        "target_id": uuid4(),
        "category": Category.R1,
        "now": NOW,
        "today": NOW.date(),
    }
    values.update(overrides)
    return registered_received_at(**values)


def test_a_guest_complaint_counts_from_the_e_mail_arrival() -> None:
    assert _call() == RECEIVED


def test_a_staff_report_counts_from_now() -> None:
    assert (
        _call(kind=CaseKind.STAFF_REPORT, reporter_email=None, target_type=TargetType.USER) == NOW
    )


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"kind": CaseKind.REPORT}, "VALIDATION_FAILED"),
        ({"reporter_email": None}, "VALIDATION_FAILED"),
        ({"received_at": NOW + timedelta(minutes=1)}, "VALIDATION_FAILED"),
        ({"kind": CaseKind.STAFF_REPORT}, "VALIDATION_FAILED"),
        ({"target_type": TargetType.USER}, "REPORT_CATEGORY_NOT_ALLOWED"),
        ({"target_id": None}, "REPORT_TARGET_ID_REQUIRED"),
        (
            {"kind": CaseKind.STAFF_REPORT, "reporter_email": None, "target_id": None},
            "REPORT_TARGET_ID_REQUIRED",
        ),
    ],
)
def test_registration_refuses_what_the_rules_forbid(overrides: dict[str, Any], code: str) -> None:
    with pytest.raises(ApplicationError) as raised:
        _call(**overrides)
    assert raised.value.code == code
