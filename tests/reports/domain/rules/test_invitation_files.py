"""Invitation-report file rules (story 10-19; BRQ-13 S9 steps 3-5, R15, A24, A25, AC21)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest

from app.modules.reports.domain.entities import (
    InvitationCooldownRecord,
    InvitationFileReportRecord,
    InvitationFileState,
    ReplyTemplateRecord,
)
from app.modules.reports.domain.enums import (
    ActionType,
    CaseOutcome,
    CaseStatus,
    GroupDecision,
    GroupStatus,
    ReplyTemplatePurpose,
    RestrictionKind,
)
from app.modules.reports.domain.exceptions import (
    AdminReportDurationInvalidError,
    AdminReportFileAlreadyDecidedError,
    AdminReportFileNotFoundError,
    AdminReportRuleRequiredError,
)
from app.modules.reports.domain.rules.invitation_files import (
    cooldown_view,
    file_reply_outcome,
    file_reply_text,
    is_file_overdue,
    open_file,
    plan_file_measure,
)

NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


def _file(status: GroupStatus) -> InvitationFileState:
    return InvitationFileState(
        id=uuid4(),
        sender_user_id=uuid4(),
        status=status,
        decision=None,
        opened_at=NOW,
        decided_at=None,
        closed_at=None,
        nearest_due_at=NOW + timedelta(days=20),
    )


def _plan(**overrides: Any) -> Any:
    values: dict[str, Any] = {
        "decision": GroupDecision.INVITATION_COOLDOWN,
        "rule_code": "P12",
        "reason": "Mass invitations to unrelated people.",
        "cooldown_days": 14,
        "has_automatic_cooldown": False,
    }
    values.update(overrides)
    return plan_file_measure(**values)


def test_only_an_open_file_can_be_decided() -> None:
    file = _file(GroupStatus.OPEN)

    assert open_file(file) is file
    with pytest.raises(AdminReportFileNotFoundError):
        open_file(None)
    for status in (GroupStatus.DECIDED, GroupStatus.REPLIED, GroupStatus.CLOSED):
        with pytest.raises(AdminReportFileAlreadyDecidedError):
            open_file(_file(status))


def test_no_violation_writes_no_action_and_takes_no_days() -> None:
    plan = _plan(
        decision=GroupDecision.NO_VIOLATION, rule_code=None, reason=None, cooldown_days=None
    )

    assert plan.action_type is None
    with pytest.raises(AdminReportDurationInvalidError):
        _plan(decision=GroupDecision.NO_VIOLATION, cooldown_days=7)


def test_a_warning_needs_a_rule_and_the_facts_and_no_days() -> None:
    assert _plan(decision=GroupDecision.WARNING, cooldown_days=None).action_type is ActionType.WARN
    with pytest.raises(AdminReportRuleRequiredError):
        _plan(decision=GroupDecision.WARNING, cooldown_days=None, rule_code=None)
    with pytest.raises(AdminReportRuleRequiredError):
        _plan(decision=GroupDecision.WARNING, cooldown_days=None, reason="   ")
    with pytest.raises(AdminReportDurationInvalidError):
        _plan(decision=GroupDecision.WARNING, cooldown_days=10)


def test_a_cooldown_restricts_inviting_for_7_to_30_days() -> None:
    plan = _plan(cooldown_days=30)

    assert plan.action_type is ActionType.RESTRICT
    assert plan.restriction_kind is RestrictionKind.INVITATION_COOLDOWN
    assert plan.duration_days == 30
    for days in (None, 6, 31):
        with pytest.raises(AdminReportDurationInvalidError):
            _plan(cooldown_days=days)
    with pytest.raises(AdminReportRuleRequiredError):
        _plan(reason=None)


def test_an_active_automatic_cooldown_is_confirmed_without_a_second_action() -> None:
    plan = _plan(cooldown_days=None, has_automatic_cooldown=True)

    assert plan.action_type is None
    assert plan.duration_days is None
    with pytest.raises(AdminReportRuleRequiredError):
        _plan(cooldown_days=None, has_automatic_cooldown=True, rule_code=None)


def test_the_reporter_learns_only_action_taken_or_no_violation_found() -> None:
    assert file_reply_outcome(GroupDecision.NO_VIOLATION) is CaseOutcome.NO_VIOLATION_FOUND
    assert file_reply_outcome(GroupDecision.WARNING) is CaseOutcome.ACTION_TAKEN
    assert file_reply_outcome(GroupDecision.INVITATION_COOLDOWN) is CaseOutcome.ACTION_TAKEN


def test_the_reply_is_the_template_in_the_reporters_language_with_their_case_number() -> None:
    template = ReplyTemplateRecord(
        id=uuid4(),
        code="invitation_file_action_taken",
        purpose=ReplyTemplatePurpose.INVITATION_FILE,
        outcome="action_taken",
        texts={
            "ru": {"title": "Приняты меры", "body": "Обращение {case_number}: приняты меры."},
            "en": {"title": "Action taken", "body": "Report {case_number}: action taken."},
        },
    )

    assert (
        file_reply_text(template, "en", "KZ-2026-000007") == "Report KZ-2026-000007: action taken."
    )
    assert file_reply_text(template, "kk", "KZ-2026-000007") == (
        "Обращение KZ-2026-000007: приняты меры."
    )


def test_a_file_is_overdue_while_a_reporter_waits_past_their_own_deadline() -> None:
    def report(status: CaseStatus, due_at: datetime) -> InvitationFileReportRecord:
        return InvitationFileReportRecord(
            case_id=uuid4(),
            case_number="KZ-2026-000001",
            reporter_user_id=uuid4(),
            invitation_id=uuid4(),
            created_at=due_at - timedelta(days=20),
            due_at=due_at,
            status=status,
        )

    past = NOW - timedelta(hours=1)
    assert is_file_overdue([report(CaseStatus.RECEIVED, past)], NOW) is True
    assert is_file_overdue([report(CaseStatus.ANSWERED, past)], NOW) is False
    assert is_file_overdue([report(CaseStatus.TRIAGED, NOW + timedelta(days=1))], NOW) is False


def test_a_cooldown_is_active_until_its_end_unless_it_ended_early() -> None:
    def cooldown(ends_at: datetime | None, ended_at: datetime | None) -> InvitationCooldownRecord:
        return InvitationCooldownRecord(
            id=uuid4(),
            source="automated",
            applied_at=NOW - timedelta(days=2),
            ends_at=ends_at,
            ended_at=ended_at,
        )

    running = cooldown_view(cooldown(NOW + timedelta(days=28), None), NOW)
    lifted = cooldown_view(cooldown(NOW + timedelta(days=28), NOW - timedelta(days=1)), NOW)
    finished = cooldown_view(cooldown(NOW - timedelta(minutes=1), None), NOW)

    assert (running.is_active, running.until) == (True, NOW + timedelta(days=28))
    assert (lifted.is_active, lifted.until) == (False, NOW - timedelta(days=1))
    assert finished.is_active is False


def test_an_automatic_cooldown_past_its_end_is_not_in_effect() -> None:
    from app.modules.reports.domain.enums import AutomatedDecisionStatus
    from app.modules.reports.domain.rules.invitation_files import is_cooldown_in_effect

    applied = AutomatedDecisionStatus.APPLIED
    assert is_cooldown_in_effect(applied, NOW + timedelta(days=1), NOW) is True
    assert is_cooldown_in_effect(applied, NOW - timedelta(seconds=1), NOW) is False
    assert is_cooldown_in_effect(AutomatedDecisionStatus.LIFTED, None, NOW) is False
