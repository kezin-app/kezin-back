"""Rules of the suspected-minor age check (BRQ-13 A7; BRQ-01 A15; Decision Q-REPORTS-7)."""

from app.modules.reports.domain.entities import ModerationActionRecord
from app.modules.reports.domain.enums import ActionType
from app.modules.reports.domain.exceptions import (
    AdminReportAgeCheckNotPendingError,
    AdminReportRuleRequiredError,
    ReportDecisionNotFoundError,
)


def check_age_check_reason(rule_code: str, reason: str) -> None:
    """Both outcomes are decisions about a person: a rule and the facts are mandatory (R6)."""
    if not rule_code or not reason.strip():
        raise AdminReportRuleRequiredError


def pending_age_check(action: ModerationActionRecord | None) -> ModerationActionRecord:
    """The suspected-minor suspension whose check still runs: not decided, not expired by the
    job, and not reverted (an upheld appeal or a restore already ended it)."""
    if action is None:
        raise ReportDecisionNotFoundError
    if (
        action.action_type is not ActionType.SUSPEND
        or not action.is_suspected_minor
        or action.age_check_outcome is not None
        or action.is_reverted
    ):
        raise AdminReportAgeCheckNotPendingError
    return action
