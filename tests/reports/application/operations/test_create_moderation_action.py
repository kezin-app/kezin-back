import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.modules.reports.application.operations.create_moderation_action_operation import (
    CreateActionCommand,
    create_moderation_action,
)
from app.modules.reports.domain.enums import (
    ActionType,
    ActorKind,
    LiftReason,
    RestrictionKind,
    Severity,
    TargetType,
)
from app.modules.reports.domain.exceptions import (
    AdminReportActionAlreadyRevertedError,
    AdminReportActionNotRevertibleError,
    AdminReportCaseRequiredError,
    AdminReportRuleRequiredError,
    ReportCaseNotFoundError,
    ReportDecisionNotFoundError,
)
from tests.reports.application.fakes import FakeActions, FakeOutbox, record_of

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
CASE = uuid4()
USER = uuid4()


def _command(**changes: object) -> CreateActionCommand:
    values: dict[str, object] = {
        "action_type": ActionType.SUSPEND,
        "actor_kind": ActorKind.STAFF,
        "actor_staff_id": uuid4(),
        "target_type": TargetType.USER,
        "target_id": USER,
        "subject_user_id": USER,
        "case_id": CASE,
        "duration_days": 10,
        "rule_code": "P19",
        "reason": "Facts relied on.",
        "severity": Severity.S2,
    }
    values.update(changes)
    return CreateActionCommand(**values)  # type: ignore[arg-type]


def _run(
    command: CreateActionCommand,
    actions: FakeActions | None = None,
    outbox: FakeOutbox | None = None,
):
    actions = actions or FakeActions(cases={CASE})
    outbox = outbox or FakeOutbox()
    created = asyncio.run(
        create_moderation_action(command, actions=actions, outbox=outbox, now=NOW)  # type: ignore[arg-type]
    )
    return created, actions, outbox


def test_a_suspension_is_stored_with_its_times_and_emits_applied() -> None:
    created, actions, outbox = _run(_command())

    action = created.action
    assert actions.added == [action]
    assert action.ends_at == NOW + timedelta(days=10) and action.appeal_until == NOW + timedelta(
        days=14
    )
    assert action.applied_emitted_at == NOW and created.effect_emitted is True
    (event,) = outbox.events
    assert event.name == "reports.moderation_action.applied" and event.version == 3
    assert event.payload["action_id"] == action.id and event.payload["rule_code"] == "P19"
    assert event.payload["ends_at"] == action.ends_at and event.payload["subject_user_id"] == USER
    assert "reason" not in event.payload


def test_a_non_s1_ban_is_scheduled_and_emits_nothing_yet() -> None:
    created, _, outbox = _run(_command(action_type=ActionType.BAN, duration_days=None))

    assert created.action.starts_at == NOW + timedelta(hours=24)
    assert created.action.applied_emitted_at is None and created.effect_emitted is False
    assert outbox.events == []


def test_an_s1_ban_starts_at_once() -> None:
    created, _, outbox = _run(
        _command(action_type=ActionType.BAN, duration_days=None, severity=Severity.S1)
    )

    assert created.action.starts_at == NOW and outbox.names() == [
        "reports.moderation_action.applied"
    ]


def test_a_restore_reverts_the_action_and_takes_its_target() -> None:
    actions = FakeActions(cases={CASE})
    original, _, _ = _run(_command(), actions)
    outbox = FakeOutbox()

    created, _, _ = _run(
        CreateActionCommand(
            action_type=ActionType.RESTORE,
            actor_kind=ActorKind.STAFF,
            actor_staff_id=uuid4(),
            case_id=CASE,
            reverts_action_id=original.action.id,
            restore_reason=LiftReason.APPEAL_UPHELD,
        ),
        actions,
        outbox,
    )

    assert created.action.target_id == USER and created.action.subject_user_id == USER
    assert created.action.appeal_until is None and created.action.rule_code is None
    (event,) = outbox.events
    assert event.name == "reports.moderation_action.reverted" and event.version == 2
    assert event.payload["reverted_action_id"] == original.action.id
    assert event.payload["reverted_action_type"] == "suspend"
    assert event.payload["lift_reason"] == "appeal_upheld"
    assert event.payload["reverted_was_applied"] is True


def test_cancelling_a_scheduled_ban_says_it_was_never_applied() -> None:
    actions = FakeActions(cases={CASE})
    ban, _, _ = _run(_command(action_type=ActionType.BAN, duration_days=None), actions)
    assert ban.action.applied_emitted_at is None

    _, _, outbox = _run(
        CreateActionCommand(
            action_type=ActionType.RESTORE,
            actor_kind=ActorKind.STAFF,
            actor_staff_id=uuid4(),
            case_id=CASE,
            reverts_action_id=ban.action.id,
        ),
        actions,
    )

    (event,) = outbox.events
    assert event.payload["reverted_was_applied"] is False


def test_a_restore_defaults_to_moderator_lifted() -> None:
    actions = FakeActions(cases={CASE})
    original, _, _ = _run(_command(), actions)

    created, _, outbox = _run(
        CreateActionCommand(
            action_type=ActionType.RESTORE,
            actor_kind=ActorKind.STAFF,
            actor_staff_id=uuid4(),
            case_id=CASE,
            reverts_action_id=original.action.id,
        ),
        actions,
    )

    assert created.action.restore_reason is LiftReason.MODERATOR_LIFTED


def test_a_restore_of_a_missing_reverted_or_unrevertible_action_is_refused() -> None:
    actions = FakeActions(cases={CASE})
    original, _, _ = _run(_command(), actions)
    warning, _, _ = _run(_command(action_type=ActionType.WARN, duration_days=None), actions)
    restore = CreateActionCommand(
        action_type=ActionType.RESTORE,
        actor_kind=ActorKind.STAFF,
        actor_staff_id=uuid4(),
        case_id=CASE,
    )
    from dataclasses import replace

    _run(replace(restore, reverts_action_id=original.action.id), actions)

    with pytest.raises(ReportDecisionNotFoundError):
        _run(replace(restore, reverts_action_id=uuid4()), actions)
    with pytest.raises(ReportDecisionNotFoundError):
        _run(restore, actions)
    with pytest.raises(AdminReportActionAlreadyRevertedError):
        _run(replace(restore, reverts_action_id=original.action.id), actions)
    with pytest.raises(AdminReportActionNotRevertibleError):
        _run(replace(restore, reverts_action_id=warning.action.id), actions)


def test_a_lifted_automated_decision_is_stored_and_emits_no_action_event() -> None:
    created, _, outbox = _run(
        _command(
            action_type=ActionType.LIFT_AUTOMATED_DECISION,
            duration_days=None,
            automated_decision_id=uuid4(),
        )
    )

    assert created.action.restore_reason is LiftReason.MODERATOR_LIFTED
    assert created.effect_emitted is False and outbox.events == []


def test_a_case_is_required_unless_an_authority_order_is_given() -> None:
    with pytest.raises(AdminReportCaseRequiredError):
        _run(_command(case_id=None))
    created, _, _ = _run(_command(case_id=None, authority_order_ref="Order 12"))
    assert created.action.case_id is None and created.action.authority_order_ref == "Order 12"


def test_an_unknown_case_and_a_missing_rule_are_refused_before_anything_is_stored() -> None:
    actions = FakeActions(cases={CASE})

    with pytest.raises(ReportCaseNotFoundError):
        _run(_command(case_id=uuid4()), actions)
    with pytest.raises(AdminReportRuleRequiredError):
        _run(_command(rule_code=None), actions)
    assert actions.added == []


def test_a_restriction_carries_its_kind_into_the_event() -> None:
    _, _, outbox = _run(
        _command(
            action_type=ActionType.RESTRICT,
            restriction_kind=RestrictionKind.INVITATION_COOLDOWN,
            duration_days=14,
        )
    )

    assert outbox.events[0].payload["restriction_kind"] == "invitation_cooldown"
    assert record_of  # the fake builds records the dispatch tests read
    assert UUID
