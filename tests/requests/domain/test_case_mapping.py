"""Reports case statuses as request states (Decision R6, R7)."""

import pytest

from app.modules.requests.domain.enums import RequestType, StatusDetail
from app.modules.requests.domain.rules.case_mapping import case_detail

D = StatusDetail


@pytest.mark.parametrize(
    ("status", "detail"),
    [
        ("received", D.RECEIVED),
        ("triaged", D.IN_REVIEW),
        ("decided", D.IN_REVIEW),
        ("answered", D.ANSWERED),
        ("appealed", D.APPEALED),
        ("closed", D.CLOSED),
        ("archived", None),
    ],
)
def test_report_statuses(status: str, detail: StatusDetail | None) -> None:
    assert case_detail(RequestType.REPORT, status, None) is detail


@pytest.mark.parametrize(
    ("status", "appeal_outcome", "detail"),
    [
        ("received", None, D.UNDER_REVIEW),
        ("triaged", None, D.UNDER_REVIEW),
        ("decided", "upheld", D.UNDER_REVIEW),
        ("answered", "upheld", D.UPHELD),
        ("answered", "rejected", D.REJECTED),
        ("closed", "resolved", D.RESOLVED),
        ("answered", None, None),
        ("closed", "partial", None),
        ("appealed", None, None),
    ],
)
def test_appeal_statuses_end_with_the_appeal_outcome(
    status: str, appeal_outcome: str | None, detail: StatusDetail | None
) -> None:
    assert case_detail(RequestType.APPEAL, status, appeal_outcome) is detail
