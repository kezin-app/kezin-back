"""Reasoned reply and appeal decision rules (BRQ-13 S1 steps 5-6, A3, A4, R1, 4.6; BRQ-11 S2
step 3, R3, R4, A8, A10). Pure rules over facts the use case read under lock."""

from datetime import datetime, timedelta
from uuid import UUID

from app.modules.reports.domain.entities import ReplyTemplateRecord
from app.modules.reports.domain.enums import (
    CaseKind,
    CaseOutcome,
    CaseStatus,
    ReplyTemplatePurpose,
    Severity,
)
from app.modules.reports.domain.exceptions import (
    AdminReportAppealPauseActiveError,
    AdminReportFieldInvalidError,
    AdminReportReplyNotAllowedError,
    AdminReportTemplateNotFoundError,
)

APPEAL_WINDOW = timedelta(days=14)
APPEAL_REVIEW_PAUSE = timedelta(hours=24)
REPLYABLE_KINDS = frozenset({CaseKind.REPORT, CaseKind.GUEST_COMPLAINT})
# Statuses before the reply: `decided` is passed through on the way to `answered` (4.6).
UNANSWERED_STATUSES = frozenset({CaseStatus.RECEIVED, CaseStatus.TRIAGED, CaseStatus.DECIDED})


def is_replyable(kind: CaseKind, status: CaseStatus) -> bool:
    """A report or guest complaint that has had no reply yet."""
    return kind in REPLYABLE_KINDS and status in UNANSWERED_STATUSES


def check_reply_allowed(kind: CaseKind, status: CaseStatus) -> None:
    if not is_replyable(kind, status):
        raise AdminReportReplyNotAllowedError


def check_bad_faith(outcome: CaseOutcome, is_bad_faith: bool) -> None:
    """Bad faith marks an unfounded report only (BRQ-11 R4)."""
    if is_bad_faith and outcome is not CaseOutcome.NO_VIOLATION_FOUND:
        raise AdminReportFieldInvalidError("is_bad_faith")


def reply_purpose(kind: CaseKind) -> ReplyTemplatePurpose:
    return (
        ReplyTemplatePurpose.GUEST_REPLY
        if kind is CaseKind.GUEST_COMPLAINT
        else ReplyTemplatePurpose.REPORT_REPLY
    )


def check_template(
    template: ReplyTemplateRecord | None, purpose: ReplyTemplatePurpose, outcome: str
) -> None:
    """The template exists, is active (the repository reads active ones only), serves the
    purpose and, when it names an outcome, fits the chosen one."""
    if (
        template is None
        or template.purpose is not purpose
        or (template.outcome is not None and template.outcome != outcome)
    ):
        raise AdminReportTemplateNotFoundError


def appeal_until(replied_at: datetime) -> datetime:
    return replied_at + APPEAL_WINDOW


def check_appeal_pause(
    *,
    decided_by_staff_id: UUID | None,
    decision_severity: Severity | None,
    reviewer_staff_id: UUID,
    appeal_created_at: datetime,
    now: datetime,
) -> None:
    """An appeal of the reviewer's own S1 decision waits 24 hours from its filing, so it is
    reviewed in a separate sitting (BRQ-13 A4, D-21)."""
    if decided_by_staff_id is None or decided_by_staff_id != reviewer_staff_id:
        return
    if decision_severity is not Severity.S1:
        return
    retry_at = appeal_created_at + APPEAL_REVIEW_PAUSE
    if now < retry_at:
        raise AdminReportAppealPauseActiveError(retry_at)
