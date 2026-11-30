from datetime import UTC, datetime, timedelta

import pytest

from app.modules.reports.domain.enums import Severity
from app.modules.reports.domain.rules.deadlines import (
    appeal_target_due_at,
    appeal_until,
    deadline_alert_at,
    due_at,
    target_due_at,
    triage_due_at,
)

NOW = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)


def test_the_legal_deadline_is_twenty_calendar_days() -> None:
    assert due_at(NOW) == NOW + timedelta(days=20)


@pytest.mark.parametrize(
    ("severity", "hours"),
    [(Severity.S1, 4), (Severity.S2, 24), (Severity.S3, 48), (Severity.S4, 48), (None, 48)],
)
def test_triage_deadline_by_severity(severity: Severity | None, hours: int) -> None:
    assert triage_due_at(NOW, severity) == NOW + timedelta(hours=hours)


@pytest.mark.parametrize(
    ("severity", "days"),
    [(Severity.S1, 5), (Severity.S2, 5), (Severity.S3, 10), (Severity.S4, 10), (None, 10)],
)
def test_target_deadline_by_severity(severity: Severity | None, days: int) -> None:
    assert target_due_at(NOW, severity) == NOW + timedelta(days=days)


def test_appeal_and_window_deadlines() -> None:
    assert appeal_target_due_at(NOW) == NOW + timedelta(days=10)
    assert appeal_until(NOW) == NOW + timedelta(days=14)


def test_the_alert_fires_at_eighty_percent_of_the_legal_deadline() -> None:
    assert deadline_alert_at(NOW) == NOW + timedelta(days=16)
