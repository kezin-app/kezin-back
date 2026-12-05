from datetime import UTC, datetime, timedelta

from app.modules.incidents.domain.enums import IncidentClassification
from app.modules.incidents.domain.rules.authority_deadline import (
    is_authority_overdue,
    is_discovered_in_future,
)

NOW = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
DUE = NOW - timedelta(minutes=1)


def test_a_discovery_after_the_clock_is_in_the_future() -> None:
    assert is_discovered_in_future(NOW + timedelta(seconds=1), NOW)
    assert not is_discovered_in_future(NOW, NOW)
    assert not is_discovered_in_future(NOW - timedelta(days=3), NOW)


def test_a_passed_deadline_without_authority_notice_is_overdue() -> None:
    assert is_authority_overdue(
        authority_due_at=DUE,
        authority_notified_at=None,
        classification=IncidentClassification.UNDETERMINED,
        now=NOW,
    )
    assert is_authority_overdue(
        authority_due_at=DUE,
        authority_notified_at=None,
        classification=IncidentClassification.PERSONAL_DATA_BREACH,
        now=NOW,
    )


def test_the_deadline_itself_is_not_overdue_yet() -> None:
    assert not is_authority_overdue(
        authority_due_at=NOW,
        authority_notified_at=None,
        classification=IncidentClassification.UNDETERMINED,
        now=NOW,
    )


def test_a_notified_authority_or_a_non_breach_is_never_overdue() -> None:
    assert not is_authority_overdue(
        authority_due_at=DUE,
        authority_notified_at=DUE + timedelta(hours=2),
        classification=IncidentClassification.PERSONAL_DATA_BREACH,
        now=NOW,
    )
    assert not is_authority_overdue(
        authority_due_at=DUE,
        authority_notified_at=None,
        classification=IncidentClassification.NOT_PERSONAL_DATA_BREACH,
        now=NOW,
    )
