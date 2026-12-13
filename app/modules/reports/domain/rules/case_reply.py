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


# Kinds nobody is answered on: a pre-publication review and a case staff opened (4.3, 4.6).
NO_REPLY_KINDS = frozenset({CaseKind.EVENT_REVIEW, CaseKind.STAFF_REPORT})
CASE_NUMBER_PLACEHOLDER = "{case_number}"
REPLY_TEXT_MAX_LENGTH = 4000


def decides_case(kind: CaseKind, status: CaseStatus, *, is_interim: bool) -> bool:
    """An action is the decision of a case without a reply step (`received` or `triaged` ->
    `decided`); an interim measure is not a decision yet (BRQ-13 S1 step 4)."""
    return (
        kind in NO_REPLY_KINDS
        and status in {CaseStatus.RECEIVED, CaseStatus.TRIAGED}
        and not is_interim
    )


def awaits_answer(kind: CaseKind, status: CaseStatus) -> bool:
    """The case is still open work: its deadlines run and it stays in the queue. A `decided`
    case of a kind without a reply has nothing left to do (BRQ-13 S1 step 6)."""
    if status not in UNANSWERED_STATUSES:
        return False
    return not (status is CaseStatus.DECIDED and kind in NO_REPLY_KINDS)


def is_due_to_close(
    kind: CaseKind,
    status: CaseStatus,
    *,
    appeal_until_at: datetime | None,
    decided_at: datetime | None,
    now: datetime,
) -> bool:
    """The 14-day appeal window passed: since the reply, or, without a reply step, since the
    decision (BRQ-11 S2 step 3, AC5)."""
    if status is CaseStatus.ANSWERED:
        return appeal_until_at is not None and appeal_until_at <= now
    if status is CaseStatus.DECIDED and kind in NO_REPLY_KINDS:
        return decided_at is not None and decided_at + APPEAL_WINDOW <= now
    return False


def fill_case_number(text: str, case_number: str, *, opened_case_number: str | None = None) -> str:
    """The reply of one case: its own number for the placeholder, and for the number of the
    case the moderator opened, so a grouped reply never carries another reporter's number
    (BRQ-13 A3, R15)."""
    filled = text.replace(CASE_NUMBER_PLACEHOLDER, case_number)
    if opened_case_number is not None:
        filled = filled.replace(opened_case_number, case_number)
    if len(filled) > REPLY_TEXT_MAX_LENGTH:
        raise AdminReportFieldInvalidError("reply_text")
    return filled


def template_purposes(kind: CaseKind) -> frozenset[ReplyTemplatePurpose]:
    """The template purposes a case of this kind can be answered with."""
    if kind is CaseKind.APPEAL:
        return frozenset({ReplyTemplatePurpose.APPEAL_DECISION})
    if kind in REPLYABLE_KINDS:
        return frozenset({reply_purpose(kind)})
    return frozenset()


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
