from datetime import UTC, datetime, timedelta

from app.modules.reports.domain.rules.case_deadlines import deadline_marks

RECEIVED = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
DUE = RECEIVED + timedelta(days=20)


def _marks(now: datetime, **changes: object):  # type: ignore[no-untyped-def]
    values = {
        "received_at": RECEIVED,
        "due_at": DUE,
        "review_due_at": None,
        "alerted": False,
        "overdue": False,
        "now": now,
    }
    values.update(changes)
    return deadline_marks(**values)  # type: ignore[arg-type]


def test_nothing_is_marked_before_80_percent_of_the_time() -> None:
    marks = _marks(RECEIVED + timedelta(days=16) - timedelta(seconds=1))
    assert (marks.alert, marks.overdue) == (False, False)


def test_the_alert_comes_at_80_percent_and_overdue_at_the_deadline() -> None:
    at_80 = _marks(RECEIVED + timedelta(days=16))
    at_due = _marks(DUE)

    assert (at_80.alert, at_80.overdue) == (True, False)
    assert (at_due.alert, at_due.overdue) == (True, True)


def test_a_mark_is_never_set_twice() -> None:
    marks = _marks(DUE + timedelta(days=1), alerted=True, overdue=True)
    assert (marks.alert, marks.overdue) == (False, False)
    assert _marks(DUE, alerted=True).overdue is True


def test_the_earlier_review_deadline_of_an_objection_counts() -> None:
    review = RECEIVED + timedelta(days=3)

    marks = _marks(review, review_due_at=review)

    assert (marks.alert, marks.overdue) == (True, True)
