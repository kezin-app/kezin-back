from datetime import UTC, datetime, timedelta

from app.modules.incidents.domain.enums import IncidentClassification
from app.modules.incidents.domain.rules.authority_deadline import (
    DeadlineMarks,
    deadline_75_point,
    deadline_marks,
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


DISCOVERED = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
AUTHORITY_DUE = DISCOVERED + timedelta(days=1)
POINT_75 = DISCOVERED + timedelta(hours=18)


def _marks(
    now: datetime,
    *,
    alerted_75_at: datetime | None = None,
    overdue_alerted_at: datetime | None = None,
) -> DeadlineMarks:
    return deadline_marks(
        discovered_at=DISCOVERED,
        authority_due_at=AUTHORITY_DUE,
        alerted_75_at=alerted_75_at,
        overdue_alerted_at=overdue_alerted_at,
        now=now,
    )


def test_the_75_percent_point_lies_three_quarters_from_discovery_to_the_deadline() -> None:
    assert deadline_75_point(discovered_at=DISCOVERED, authority_due_at=AUTHORITY_DUE) == POINT_75
    # A Friday incident with a Monday deadline: 75 % of 72 hours.
    friday = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
    assert deadline_75_point(
        discovered_at=friday, authority_due_at=friday + timedelta(days=3)
    ) == friday + timedelta(hours=54)


def test_nothing_is_due_before_the_75_percent_point() -> None:
    assert _marks(POINT_75 - timedelta(seconds=1)) == DeadlineMarks(False, False)


def test_the_75_percent_flag_is_due_from_its_point_until_it_is_set() -> None:
    assert _marks(POINT_75) == DeadlineMarks(deadline_75=True, overdue=False)
    assert _marks(POINT_75, alerted_75_at=POINT_75) == DeadlineMarks(False, False)


def test_the_overdue_flag_is_due_at_the_deadline_until_it_is_set() -> None:
    assert _marks(AUTHORITY_DUE, alerted_75_at=POINT_75) == DeadlineMarks(False, True)
    assert _marks(
        AUTHORITY_DUE, alerted_75_at=POINT_75, overdue_alerted_at=AUTHORITY_DUE
    ) == DeadlineMarks(False, False)


def test_a_late_run_reaches_both_points_at_once() -> None:
    assert _marks(AUTHORITY_DUE + timedelta(hours=2)) == DeadlineMarks(True, True)
