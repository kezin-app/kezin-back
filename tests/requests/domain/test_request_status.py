"""The forward-only state machine of the requests projection (requests.md §3;
requests-design.md §Ordering)."""

import pytest

from app.modules.requests.domain.enums import RequestStatus, RequestType, StatusDetail
from app.modules.requests.domain.rules.request_status import may_move, status_for

D = StatusDetail
T = RequestType


@pytest.mark.parametrize(
    ("request_type", "detail", "status"),
    [
        (T.JOIN_REQUEST, D.APPROVED_WAITLISTED, RequestStatus.UNDER_REVIEW),
        (T.JOIN_REQUEST, D.EXPIRED, RequestStatus.REJECTED),
        (T.REPORT, D.IN_REVIEW, RequestStatus.UNDER_REVIEW),
        (T.REPORT, D.APPEALED, RequestStatus.DONE),
        (T.APPEAL, D.UPHELD, RequestStatus.APPROVED),
        (T.EXPORT, D.READY, RequestStatus.DONE),
        (T.MODERATION_DECISION, D.LIFTED, RequestStatus.DONE),
    ],
)
def test_status_follows_the_detail(
    request_type: RequestType, detail: StatusDetail, status: RequestStatus
) -> None:
    assert status_for(request_type, detail) is status


def test_a_detail_of_another_type_has_no_status() -> None:
    assert status_for(T.EXPORT, D.PENDING) is None


@pytest.mark.parametrize(
    ("request_type", "current", "new"),
    [
        (T.JOIN_REQUEST, D.PENDING, D.APPROVED_WAITLISTED),
        (T.JOIN_REQUEST, D.APPROVED_WAITLISTED, D.APPROVED),
        (T.JOIN_REQUEST, D.APPROVED_WAITLISTED, D.EXPIRED),
        (T.REPORT, D.ANSWERED, D.APPEALED),
        (T.REPORT, D.APPEALED, D.CLOSED),
        (T.EXPORT, D.READY, D.EXPIRED),
        (T.MODERATION_DECISION, D.APPEALED, D.UPHELD),
    ],
)
def test_forward_moves_are_allowed(
    request_type: RequestType, current: StatusDetail, new: StatusDetail
) -> None:
    assert may_move(request_type, current, new)


@pytest.mark.parametrize(
    ("request_type", "current", "new"),
    [
        (T.JOIN_REQUEST, D.APPROVED, D.PENDING),
        (T.JOIN_REQUEST, D.CANCELLED, D.APPROVED),
        (T.JOIN_REQUEST, D.DECLINED, D.EXPIRED),
        (T.JOIN_REQUEST, D.APPROVED_WAITLISTED, D.PENDING),
        (T.JOIN_REQUEST, D.PENDING, D.PENDING),
        (T.REPORT, D.CLOSED, D.ANSWERED),
        (T.EXPORT, D.EXPIRED, D.READY),
        (T.APPEAL, D.REJECTED, D.UNDER_REVIEW),
    ],
)
def test_backward_and_terminal_moves_are_refused(
    request_type: RequestType, current: StatusDetail, new: StatusDetail
) -> None:
    assert not may_move(request_type, current, new)
