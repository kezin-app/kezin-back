"""Who can appeal what, and until when (BRQ-11 S2 step 3, S4, S5 step 3, R3, R7, A10, A12;
BRQ-02 R5). Pure rules over facts the use case read under lock."""

from datetime import datetime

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


def check_case_reply_appealable(case: AppealableCase, now: datetime) -> None:
    """The reply of an own report: answered, inside its 14-day window, once. An appeal itself
    cannot be appealed (doc 14 §11)."""
    if case.kind is not CaseKind.REPORT:
        raise ReportAppealNotAllowedError
    if case.has_appeal or case.status is CaseStatus.APPEALED:
        raise ReportAppealAlreadyFiledError
    if case.status is CaseStatus.CLOSED and case.appeal_until is not None:
        raise ReportAppealWindowClosedError
    if case.status is not CaseStatus.ANSWERED:
        raise ReportAppealNotAllowedError
    if case.appeal_until is None or now >= case.appeal_until:
        raise ReportAppealWindowClosedError


def check_decision_appealable(action: AppealableAction, now: datetime) -> None:
    """A moderation action addressed to the caller: within 14 days of the notice, not lifted,
    once (a permanent ban for S1 can be appealed once)."""
    if action.has_appeal:
        raise ReportAppealAlreadyFiledError
    if action.is_reverted or action.appeal_until is None or now >= action.appeal_until:
        raise ReportAppealWindowClosedError


def check_automated_decision_appealable(decision: AppealableDecision) -> None:
    """An automated decision that still applies, once."""
    if decision.has_appeal:
        raise ReportAppealAlreadyFiledError
    if decision.status is not AutomatedDecisionStatus.APPLIED:
        raise ReportAppealWindowClosedError
