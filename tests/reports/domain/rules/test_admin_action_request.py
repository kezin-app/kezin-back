"""Request rules of a staff moderation action (story 10-17; BRQ-13 S2, A10; AD-17; F8)."""

from typing import Any
from uuid import uuid4

import pytest

from app.modules.reports.domain.enums import ActionType, CaseKind, LiftReason, TargetType
from app.modules.reports.domain.exceptions import (
    AdminReportCaseRequiredError,
    AdminReportFieldInvalidError,
    AdminReportTargetStateConflictError,
    AdminReportTargetTypeMismatchError,
)
from app.modules.reports.domain.rules.admin_action_request import (
    check_review_round,
    validate_admin_action_fields,
)

A = ActionType


def _fields(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "action_type": A.SUSPEND,
        "target_type": TargetType.USER,
        "restore_reason": None,
        "reverts_action_id": None,
        "automated_decision_id": None,
        "expected_target_state": None,
        "review_round": None,
    }
    values.update(overrides)
    return values


def _field_of(error: AdminReportFieldInvalidError) -> str:
    return str(error.details["field_errors"][0]["field_name"])  # type: ignore[index]


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"restore_reason": LiftReason.MODERATOR_LIFTED}, "restore_reason"),
        (
            {
                "action_type": A.RESTORE,
                "reverts_action_id": uuid4(),
                "restore_reason": LiftReason.EXPIRED,
            },
            "restore_reason",
        ),
        ({"action_type": A.RESTORE}, "reverts_action_id"),
        ({"action_type": A.LIFT_AUTOMATED_DECISION}, "automated_decision_id"),
        ({"action_type": A.HIDE_CONTENT, "target_type": TargetType.EVENT}, "expected_target_state"),
        (
            {
                "action_type": A.APPROVE_EVENT,
                "target_type": TargetType.EVENT,
                "expected_target_state": "pending_review",
            },
            "review_round",
        ),
    ],
)
def test_a_missing_or_misused_field_is_named(overrides: dict[str, Any], field: str) -> None:
    with pytest.raises(AdminReportFieldInvalidError) as raised:
        validate_admin_action_fields(**_fields(**overrides))

    assert _field_of(raised.value) == field


@pytest.mark.parametrize(
    "overrides",
    [
        {},
        {
            "action_type": A.RESTORE,
            "target_type": TargetType.EVENT,
            "reverts_action_id": uuid4(),
            "restore_reason": LiftReason.APPEAL_UPHELD,
        },
        {"action_type": A.LIFT_AUTOMATED_DECISION, "automated_decision_id": uuid4()},
        {
            "action_type": A.DECLINE_EVENT,
            "target_type": TargetType.EVENT,
            "expected_target_state": "pending_review",
            "review_round": 2,
        },
    ],
)
def test_complete_requests_pass(overrides: dict[str, Any]) -> None:
    validate_admin_action_fields(**_fields(**overrides))


def test_approve_and_decline_answer_the_review_round_of_an_event_review_case() -> None:
    check_review_round(
        action_type=A.APPROVE_EVENT,
        case_kind=CaseKind.EVENT_REVIEW,
        case_review_round=2,
        review_round=2,
    )
    with pytest.raises(AdminReportTargetStateConflictError):
        check_review_round(
            action_type=A.APPROVE_EVENT,
            case_kind=CaseKind.EVENT_REVIEW,
            case_review_round=3,
            review_round=2,
        )
    with pytest.raises(AdminReportTargetTypeMismatchError):
        check_review_round(
            action_type=A.DECLINE_EVENT,
            case_kind=CaseKind.REPORT,
            case_review_round=None,
            review_round=1,
        )
    with pytest.raises(AdminReportCaseRequiredError):
        check_review_round(
            action_type=A.DECLINE_EVENT, case_kind=None, case_review_round=None, review_round=1
        )


def test_other_actions_ignore_the_review_round() -> None:
    check_review_round(
        action_type=A.SUSPEND, case_kind=None, case_review_round=None, review_round=None
    )
