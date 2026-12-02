from datetime import UTC, datetime, timedelta

import pytest

from app.modules.reports.domain.enums import CaseKind, CaseStatus
from app.modules.reports.domain.rules.reporter_view import (
    can_appeal,
    reporter_visible_status,
    visible_timeline,
)

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("status", "visible"),
    [
        (CaseStatus.RECEIVED, "received"),
        (CaseStatus.TRIAGED, "in_review"),
        (CaseStatus.DECIDED, "in_review"),
        (CaseStatus.ANSWERED, "answered"),
        (CaseStatus.APPEALED, "appealed"),
        (CaseStatus.CLOSED, "closed"),
    ],
)
def test_internal_statuses_map_to_the_reporter_view(status: CaseStatus, visible: str) -> None:
    assert reporter_visible_status(status) == visible


def test_the_timeline_shows_triaged_and_decided_once_at_the_first_time() -> None:
    history = [
        (CaseStatus.DECIDED, NOW + timedelta(hours=2)),
        (CaseStatus.RECEIVED, NOW),
        (CaseStatus.TRIAGED, NOW + timedelta(hours=1)),
        (CaseStatus.ANSWERED, NOW + timedelta(hours=3)),
    ]

    assert visible_timeline(history) == [
        ("received", NOW),
        ("in_review", NOW + timedelta(hours=1)),
        ("answered", NOW + timedelta(hours=3)),
    ]


def _can(**changes: object) -> bool:
    values: dict[str, object] = {
        "kind": CaseKind.REPORT,
        "status": CaseStatus.ANSWERED,
        "appeal_until": NOW + timedelta(days=1),
        "has_appeal": False,
        "now": NOW,
    }
    values.update(changes)
    return can_appeal(**values)  # type: ignore[arg-type]


def test_an_answered_report_inside_the_window_can_be_appealed() -> None:
    assert _can() is True


@pytest.mark.parametrize(
    "changes",
    [
        {"kind": CaseKind.APPEAL},
        {"status": CaseStatus.APPEALED},
        {"status": CaseStatus.CLOSED},
        {"status": CaseStatus.DECIDED},
        {"appeal_until": None},
        {"appeal_until": NOW},
        {"appeal_until": NOW - timedelta(seconds=1)},
        {"has_appeal": True},
    ],
)
def test_every_other_case_cannot_be_appealed(changes: dict[str, object]) -> None:
    assert _can(**changes) is False
