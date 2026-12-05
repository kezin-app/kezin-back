"""Rules of the invitation-report file (BRQ-13 S9 steps 2-5, R15, A24, A25, AC20, AC21; BRQ-11
A8, A13; BRQ-07 A6). Pure functions: the caller reads the clock once and passes `now`."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from app.modules.reports.domain.entities import (
    InvitationCooldownRecord,
    InvitationFileReportRecord,
    InvitationFileState,
    ReplyTemplateRecord,
)
from app.modules.reports.domain.enums import (
    ActionType,
    AutomatedDecisionStatus,
    CaseOutcome,
    GroupDecision,
    GroupStatus,
    RestrictionKind,
)
from app.modules.reports.domain.exceptions import (
    AdminReportDurationInvalidError,
    AdminReportFileAlreadyDecidedError,
    AdminReportFileNotFoundError,
    AdminReportRuleRequiredError,
)
from app.modules.reports.domain.rules.case_reply import UNANSWERED_STATUSES

COOLDOWN_DAYS = (7, 30)
DEFAULT_REPLY_LANGUAGE = "ru"
CASE_NUMBER_PLACEHOLDER = "{case_number}"


@dataclass(frozen=True)
class FileMeasure:
    """The moderation action the decision writes; `action_type` None writes none (no
    violation, or the automatic cooldown confirmed, A25)."""

    action_type: ActionType | None
    restriction_kind: RestrictionKind | None = None
    duration_days: int | None = None


@dataclass(frozen=True)
class CooldownView:
    is_active: bool
    until: datetime


def open_file(state: InvitationFileState | None) -> InvitationFileState:
    """A file is decided once; a new report after the decision opens a new file (A24)."""
    if state is None:
        raise AdminReportFileNotFoundError
    if state.status is not GroupStatus.OPEN:
        raise AdminReportFileAlreadyDecidedError
    return state


def plan_file_measure(
    *,
    decision: GroupDecision,
    rule_code: str | None,
    reason: str | None,
    cooldown_days: int | None,
    has_automatic_cooldown: bool,
) -> FileMeasure:
    """No violation, a warning, or the invitation cooldown of 7-30 days (S9 step 3, S2). A
    measure needs a rule and the facts for N11. An active automatic cooldown is confirmed, so the
    days are not asked and no second action is written (A25, AC21)."""
    if decision is GroupDecision.NO_VIOLATION:
        if cooldown_days is not None:
            raise AdminReportDurationInvalidError
        return FileMeasure(action_type=None)
    if not rule_code or reason is None or not reason.strip():
        raise AdminReportRuleRequiredError
    if decision is GroupDecision.WARNING:
        if cooldown_days is not None:
            raise AdminReportDurationInvalidError
        return FileMeasure(action_type=ActionType.WARN)
    if decision is not GroupDecision.INVITATION_COOLDOWN:
        raise AdminReportDurationInvalidError
    if has_automatic_cooldown:
        return FileMeasure(action_type=None)
    if cooldown_days is None or not COOLDOWN_DAYS[0] <= cooldown_days <= COOLDOWN_DAYS[1]:
        raise AdminReportDurationInvalidError
    return FileMeasure(
        action_type=ActionType.RESTRICT,
        restriction_kind=RestrictionKind.INVITATION_COOLDOWN,
        duration_days=cooldown_days,
    )


def file_reply_outcome(decision: GroupDecision) -> CaseOutcome:
    """The reporter learns only "Action taken" or "No violation found" (S9 step 4; BRQ-11 A8)."""
    if decision is GroupDecision.NO_VIOLATION:
        return CaseOutcome.NO_VIOLATION_FOUND
    return CaseOutcome.ACTION_TAKEN


def file_reply_text(template: ReplyTemplateRecord, language: str, case_number: str) -> str:
    """The template body in the reporter's language (ru when it has none) with the reporter's
    own case number."""
    texts = template.texts.get(language) or template.texts.get(DEFAULT_REPLY_LANGUAGE)
    if texts is None:
        texts = next(iter(template.texts.values()), {})
    return texts.get("body", "").replace(CASE_NUMBER_PLACEHOLDER, case_number)


def is_file_overdue(reports: Iterable[InvitationFileReportRecord], now: datetime) -> bool:
    """A reporter still waits for a reply after their own 20-day deadline (R15)."""
    return any(report.status in UNANSWERED_STATUSES and report.due_at <= now for report in reports)


def cooldown_view(cooldown: InvitationCooldownRecord, now: datetime) -> CooldownView:
    """A cooldown is active from its start until its end, unless it was lifted or reverted."""
    until = cooldown.ended_at or cooldown.ends_at or cooldown.applied_at
    is_active = (
        cooldown.ended_at is None
        and cooldown.applied_at <= now
        and (cooldown.ends_at is None or cooldown.ends_at > now)
    )
    return CooldownView(is_active=is_active, until=until)


def is_cooldown_in_effect(
    status: AutomatedDecisionStatus, ends_at: datetime | None, now: datetime
) -> bool:
    """An automatic cooldown the expiry job has not swept yet is no longer in effect."""
    return status is AutomatedDecisionStatus.APPLIED and (ends_at is None or ends_at > now)
