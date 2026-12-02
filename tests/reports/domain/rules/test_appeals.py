from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.modules.reports.domain.entities import (
    AppealableAction,
    AppealableCase,
    AppealableDecision,
)
from app.modules.reports.domain.enums import AutomatedDecisionStatus, CaseKind, CaseStatus
from app.modules.reports.domain.exceptions import (
    ReportAppealAlreadyFiledError,
    ReportAppealNotAllowedError,
    ReportAppealWindowClosedError,
)
from app.modules.reports.domain.rules.appeals import (
    check_automated_decision_appealable,
    check_case_reply_appealable,
    check_decision_appealable,
)

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def _case(**changes: object) -> AppealableCase:
    values: dict[str, object] = {
        "id": uuid4(),
        "case_number": "KZ-2026-000001",
        "kind": CaseKind.REPORT,
        "status": CaseStatus.ANSWERED,
        "outcome": None,
        "appeal_until": NOW + timedelta(days=3),
        "reporter_user_id": uuid4(),
        "reporter_email": None,
        "severity": None,
        "has_appeal": False,
    }
    values.update(changes)
    return AppealableCase(**values)  # type: ignore[arg-type]


def test_an_answered_report_inside_its_window_can_be_appealed() -> None:
    check_case_reply_appealable(_case(), NOW)


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"kind": CaseKind.APPEAL}, ReportAppealNotAllowedError),
        ({"status": CaseStatus.DECIDED}, ReportAppealNotAllowedError),
        ({"status": CaseStatus.RECEIVED, "appeal_until": None}, ReportAppealNotAllowedError),
        ({"has_appeal": True}, ReportAppealAlreadyFiledError),
        ({"status": CaseStatus.APPEALED}, ReportAppealAlreadyFiledError),
        ({"appeal_until": NOW}, ReportAppealWindowClosedError),
        ({"status": CaseStatus.CLOSED}, ReportAppealWindowClosedError),
    ],
)
def test_a_reply_that_cannot_be_appealed_names_why(changes: dict[str, object], error: type) -> None:
    with pytest.raises(error):
        check_case_reply_appealable(_case(**changes), NOW)


def test_a_decision_is_appealed_once_inside_14_days_while_it_stands() -> None:
    action = AppealableAction(uuid4(), NOW + timedelta(days=1), False, False)
    check_decision_appealable(action, NOW)

    with pytest.raises(ReportAppealAlreadyFiledError):
        check_decision_appealable(replace(action, has_appeal=True), NOW)
    for closed in (
        replace(action, appeal_until=NOW),
        replace(action, appeal_until=None),
        replace(action, is_reverted=True),
    ):
        with pytest.raises(ReportAppealWindowClosedError):
            check_decision_appealable(closed, NOW)


def test_an_automated_decision_is_appealed_once_while_applied() -> None:
    decision = AppealableDecision(uuid4(), AutomatedDecisionStatus.APPLIED, False)
    check_automated_decision_appealable(decision)

    with pytest.raises(ReportAppealAlreadyFiledError):
        check_automated_decision_appealable(replace(decision, has_appeal=True))
    with pytest.raises(ReportAppealWindowClosedError):
        check_automated_decision_appealable(
            replace(decision, status=AutomatedDecisionStatus.LIFTED)
        )
