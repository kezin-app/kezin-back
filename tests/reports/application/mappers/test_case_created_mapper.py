from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.modules.reports.application.mappers.case_created_mapper import (
    case_created_body,
    reporter_visible_status,
)
from app.modules.reports.domain.entities import CaseRecord, OpenedCase
from app.modules.reports.domain.enums import CaseKind, CaseStatus

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def test_the_body_is_the_json_of_the_acknowledgment() -> None:
    case_id = uuid4()
    opened = OpenedCase(
        CaseRecord(
            id=case_id,
            case_number="KZ-2026-000007",
            kind=CaseKind.REPORT,
            status=CaseStatus.RECEIVED,
            created_at=NOW,
            due_at=NOW + timedelta(days=20),
            review_due_at=None,
        ),
        is_existing=True,
    )

    assert case_created_body(opened) == {
        "case_id": str(case_id),
        "case_number": "KZ-2026-000007",
        "kind": "report",
        "status": "received",
        "created_at": "2026-12-01T10:00:00+00:00",
        "due_at": "2026-12-21T10:00:00+00:00",
        "review_due_at": None,
        "is_existing": True,
    }


@pytest.mark.parametrize(
    ("internal", "shown"),
    [
        ("received", "received"),
        ("triaged", "in_review"),
        ("decided", "in_review"),
        ("answered", "answered"),
        ("appealed", "appealed"),
        ("closed", "closed"),
    ],
)
def test_internal_statuses_map_to_the_reporter_visible_ones(internal: str, shown: str) -> None:
    assert reporter_visible_status(internal) == shown
