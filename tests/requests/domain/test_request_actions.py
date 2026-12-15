from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.modules.requests.domain.entities import Request
from app.modules.requests.domain.enums import RequestStatus, RequestType, StatusDetail, SubjectKind
from app.modules.requests.domain.rules.request_actions import ActionKind, allowed_actions

NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(days=3)


def _request(request_type: RequestType, detail: StatusDetail, **overrides: object) -> Request:
    values: dict[str, object] = {
        "id": uuid4(),
        "user_id": uuid4(),
        "type": request_type,
        "status": RequestStatus.DONE,
        "status_detail": detail,
        "subject_kind": SubjectKind.CASE,
        "subject_event_id": None,
        "subject_event_title": None,
        "case_number": None,
        "report_target_type": None,
        "report_category": None,
        "deadline_at": None,
        "reason_code": None,
        "reply_outcome": None,
        "appeal_until": None,
        "link_expires_at": None,
        "join_request_id": None,
        "case_id": None,
        "decision_id": None,
        "export_id": None,
        "source_aggregate_seq": 1,
        "source_updated_at": NOW,
        "created_at": NOW,
        "updated_at": NOW,
        "completed_at": None,
    }
    values.update(overrides)
    return Request(**values)  # type: ignore[arg-type]


def _kinds(request: Request) -> list[ActionKind]:
    return [action.kind for action in allowed_actions(request, NOW)]


@pytest.mark.parametrize(
    ("detail", "expected"),
    [
        (StatusDetail.PENDING, [ActionKind.CANCEL_JOIN_REQUEST]),
        (StatusDetail.APPROVED_WAITLISTED, [ActionKind.CANCEL_JOIN_REQUEST]),
        (StatusDetail.APPROVED, []),
        (StatusDetail.CANCELLED, []),
    ],
)
def test_a_join_request_can_be_cancelled_only_while_pending_or_waitlisted(
    detail: StatusDetail, expected: list[ActionKind]
) -> None:
    assert _kinds(_request(RequestType.JOIN_REQUEST, detail)) == expected


def test_an_export_downloads_only_while_ready_and_its_link_is_valid() -> None:
    ready = _request(RequestType.EXPORT, StatusDetail.READY, link_expires_at=LATER)
    expired_link = _request(RequestType.EXPORT, StatusDetail.READY, link_expires_at=NOW)

    assert allowed_actions(ready, NOW)[0].available_until == LATER
    assert _kinds(expired_link) == []
    assert _kinds(_request(RequestType.EXPORT, StatusDetail.PREPARING)) == []


def test_a_report_offers_the_reply_once_answered_and_the_appeal_inside_the_window() -> None:
    assert _kinds(_request(RequestType.REPORT, StatusDetail.RECEIVED)) == []
    assert _kinds(_request(RequestType.REPORT, StatusDetail.ANSWERED)) == [ActionKind.OPEN_REPLY]
    assert _kinds(_request(RequestType.REPORT, StatusDetail.ANSWERED, appeal_until=LATER)) == [
        ActionKind.OPEN_REPLY,
        ActionKind.APPEAL,
    ]
    assert _kinds(_request(RequestType.REPORT, StatusDetail.APPEALED, appeal_until=LATER)) == [
        ActionKind.OPEN_REPLY
    ]
    assert _kinds(_request(RequestType.REPORT, StatusDetail.ANSWERED, appeal_until=NOW)) == [
        ActionKind.OPEN_REPLY
    ]


def test_a_decision_offers_the_appeal_only_while_applied_and_in_window_and_an_appeal_its_reply() -> (
    None
):
    assert _kinds(
        _request(RequestType.MODERATION_DECISION, StatusDetail.APPLIED, appeal_until=LATER)
    ) == [ActionKind.APPEAL]
    assert (
        _kinds(_request(RequestType.MODERATION_DECISION, StatusDetail.APPEALED, appeal_until=LATER))
        == []
    )
    assert _kinds(_request(RequestType.APPEAL, StatusDetail.UNDER_REVIEW)) == []
    assert _kinds(_request(RequestType.APPEAL, StatusDetail.REJECTED)) == [ActionKind.OPEN_REPLY]
