from datetime import UTC, datetime, timedelta

import pytest

from app.modules.reports.domain.enums import (
    ActionType,
    RestrictionKind,
    Severity,
    TargetType,
)
from app.modules.reports.domain.exceptions import (
    AdminReportDurationInvalidError,
    AdminReportRuleRequiredError,
    AdminReportTargetTypeMismatchError,
)
from app.modules.reports.domain.rules.decision_status import (
    DecisionStatus,
    appeal_open,
    decision_status,
)
from app.modules.reports.domain.rules.moderation_actions import action_times, validate_action

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def _validate(**changes: object) -> None:
    values: dict[str, object] = {
        "action_type": ActionType.SUSPEND,
        "target_type": TargetType.USER,
        "restriction_kind": None,
        "duration_days": 7,
        "rule_code": "P19",
        "reason": "Facts.",
        "is_suspected_minor": False,
    }
    values.update(changes)
    validate_action(**values)  # type: ignore[arg-type]


def test_a_valid_suspension_passes() -> None:
    _validate()


@pytest.mark.parametrize("days", [None, 6, 91])
def test_a_suspension_lasts_7_to_90_days(days: int | None) -> None:
    with pytest.raises(AdminReportDurationInvalidError):
        _validate(duration_days=days)


def test_a_restriction_needs_a_kind_and_7_to_30_days() -> None:
    _validate(
        action_type=ActionType.RESTRICT,
        restriction_kind=RestrictionKind.APPROVAL_ONLY_JOINING,
        duration_days=30,
    )
    for kind, days in (
        (None, 7),
        (RestrictionKind.INVITATION_COOLDOWN, 31),
        (RestrictionKind.NO_PUBLIC_EVENT_CREATION, 6),
    ):
        with pytest.raises(AdminReportDurationInvalidError):
            _validate(action_type=ActionType.RESTRICT, restriction_kind=kind, duration_days=days)


def test_a_ban_and_a_warning_take_no_duration_and_no_restriction_kind() -> None:
    _validate(action_type=ActionType.BAN, duration_days=None)
    _validate(action_type=ActionType.WARN, duration_days=None)
    with pytest.raises(AdminReportDurationInvalidError):
        _validate(action_type=ActionType.BAN, duration_days=7)
    with pytest.raises(AdminReportDurationInvalidError):
        _validate(
            action_type=ActionType.WARN,
            duration_days=None,
            restriction_kind=RestrictionKind.INVITATION_COOLDOWN,
        )


def test_a_suspected_minor_suspension_has_no_duration() -> None:
    _validate(duration_days=None, is_suspected_minor=True)
    with pytest.raises(AdminReportDurationInvalidError):
        _validate(action_type=ActionType.WARN, duration_days=None, is_suspected_minor=True)


@pytest.mark.parametrize("field", ["rule_code", "reason"])
def test_a_restrictive_action_needs_a_rule_and_a_reason(field: str) -> None:
    for empty in (None, "", "  "):
        if field == "rule_code" and empty == "  ":
            continue
        with pytest.raises(AdminReportRuleRequiredError):
            _validate(**{field: empty})


def test_approve_and_restore_need_neither_rule_nor_reason() -> None:
    _validate(
        action_type=ActionType.APPROVE_EVENT,
        target_type=TargetType.EVENT,
        duration_days=None,
        rule_code=None,
        reason=None,
    )
    _validate(
        action_type=ActionType.RESTORE,
        target_type=TargetType.AVATAR,
        duration_days=None,
        rule_code=None,
        reason=None,
    )


@pytest.mark.parametrize(
    ("action_type", "target_type"),
    [
        (ActionType.SUSPEND, TargetType.EVENT),
        (ActionType.HIDE_PROFILE_PHOTO, TargetType.USER),
        (ActionType.HIDE_CONTENT, TargetType.COVER_PHOTO),
        (ActionType.UNPUBLISH_EVENT, TargetType.MESSAGE),
    ],
)
def test_an_action_type_applies_only_to_its_target_types(
    action_type: ActionType, target_type: TargetType
) -> None:
    with pytest.raises(AdminReportTargetTypeMismatchError):
        _validate(action_type=action_type, target_type=target_type, duration_days=None)


def test_a_non_s1_ban_starts_after_24_hours_and_an_s1_ban_at_once() -> None:
    late = action_times(
        action_type=ActionType.BAN,
        duration_days=None,
        severity=Severity.S2,
        is_suspected_minor=False,
        has_subject=True,
        now=NOW,
    )
    now_ = action_times(
        action_type=ActionType.BAN,
        duration_days=None,
        severity=Severity.S1,
        is_suspected_minor=False,
        has_subject=True,
        now=NOW,
    )

    assert late.starts_at == NOW + timedelta(hours=24) and late.ends_at is None
    assert now_.starts_at == NOW
    assert late.appeal_until == NOW + timedelta(days=14)


def test_a_suspension_ends_after_its_days_and_a_suspected_minor_has_an_age_check() -> None:
    timed = action_times(
        action_type=ActionType.SUSPEND,
        duration_days=10,
        severity=Severity.S2,
        is_suspected_minor=False,
        has_subject=True,
        now=NOW,
    )
    minor = action_times(
        action_type=ActionType.SUSPEND,
        duration_days=None,
        severity=Severity.S1,
        is_suspected_minor=True,
        has_subject=True,
        now=NOW,
    )

    assert timed.ends_at == NOW + timedelta(days=10) and timed.age_check_due_at is None
    assert minor.ends_at is None and minor.age_check_due_at == NOW + timedelta(days=7)


def test_approve_restore_and_subjectless_actions_have_no_appeal_window() -> None:
    for action_type, has_subject in (
        (ActionType.APPROVE_EVENT, True),
        (ActionType.RESTORE, True),
        (ActionType.REMOVE_CONTENT, False),
    ):
        times = action_times(
            action_type=action_type,
            duration_days=None,
            severity=None,
            is_suspected_minor=False,
            has_subject=has_subject,
            now=NOW,
        )
        assert times.appeal_until is None


def _status(**changes: object) -> DecisionStatus:
    values: dict[str, object] = {
        "is_reverted": False,
        "starts_at": NOW - timedelta(days=1),
        "ends_at": None,
        "ended_emitted": False,
        "finalized": False,
        "now": NOW,
    }
    values.update(changes)
    return decision_status(**values)  # type: ignore[arg-type]


def test_the_derived_decision_status() -> None:
    assert _status() is DecisionStatus.ACTIVE
    assert _status(is_reverted=True, starts_at=NOW + timedelta(hours=1)) is DecisionStatus.REVERTED
    assert _status(starts_at=NOW + timedelta(hours=1)) is DecisionStatus.SCHEDULED
    assert _status(ends_at=NOW) is DecisionStatus.ENDED
    assert _status(ends_at=NOW + timedelta(days=1)) is DecisionStatus.ACTIVE
    assert _status(ended_emitted=True) is DecisionStatus.ENDED
    assert _status(finalized=True) is DecisionStatus.ENDED


def test_an_appeal_is_open_once_inside_the_window_while_the_decision_stands() -> None:
    until = NOW + timedelta(days=1)

    assert appeal_open(appeal_until=until, is_reverted=False, has_appeal=False, now=NOW)
    assert not appeal_open(appeal_until=NOW, is_reverted=False, has_appeal=False, now=NOW)
    assert not appeal_open(appeal_until=until, is_reverted=True, has_appeal=False, now=NOW)
    assert not appeal_open(appeal_until=until, is_reverted=False, has_appeal=True, now=NOW)
    assert not appeal_open(appeal_until=None, is_reverted=False, has_appeal=False, now=NOW)
