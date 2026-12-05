"""Suspected-minor age check rules (story 10-19; BRQ-13 A7; BRQ-01 A15)."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.modules.reports.domain.entities import ModerationActionRecord
from app.modules.reports.domain.enums import ActionType, ActorKind, TargetType
from app.modules.reports.domain.exceptions import (
    AdminReportAgeCheckNotPendingError,
    AdminReportRuleRequiredError,
    ReportDecisionNotFoundError,
)
from app.modules.reports.domain.rules.age_checks import check_age_check_reason, pending_age_check

NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
SUSPENSION = ModerationActionRecord(
    id=uuid4(),
    case_id=uuid4(),
    group_id=None,
    actor_kind=ActorKind.STAFF,
    action_type=ActionType.SUSPEND,
    restriction_kind=None,
    target_type=TargetType.USER,
    target_id=uuid4(),
    subject_user_id=uuid4(),
    rule_code="P1",
    severity=None,
    is_interim=False,
    is_suspected_minor=True,
    expected_target_state=None,
    review_round=None,
    starts_at=NOW,
    ends_at=None,
    appeal_until=NOW + timedelta(days=14),
    age_check_due_at=NOW + timedelta(days=7),
    age_check_outcome=None,
    applied_emitted_at=NOW,
    ended_emitted_at=None,
    is_reverted=False,
    created_at=NOW,
)


def test_a_running_check_is_pending() -> None:
    assert pending_age_check(SUSPENSION) is SUSPENSION


def test_an_unknown_action_is_not_found() -> None:
    with pytest.raises(ReportDecisionNotFoundError):
        pending_age_check(None)


@pytest.mark.parametrize(
    "changes",
    [
        {"age_check_outcome": "expired"},
        {"age_check_outcome": "refuted"},
        {"is_reverted": True},
        {"is_suspected_minor": False},
        {"action_type": ActionType.BAN},
    ],
)
def test_a_decided_expired_reverted_or_ordinary_action_is_not_pending(changes: dict) -> None:
    with pytest.raises(AdminReportAgeCheckNotPendingError):
        pending_age_check(replace(SUSPENSION, **changes))


def test_both_outcomes_need_a_rule_and_the_facts() -> None:
    check_age_check_reason("P1", "The passport copy shows the person is 19.")
    with pytest.raises(AdminReportRuleRequiredError):
        check_age_check_reason("P1", "   ")
    with pytest.raises(AdminReportRuleRequiredError):
        check_age_check_reason("", "Facts.")
