"""The reports moderation payloads chats reads (`_events.md` `reports.moderation_action.applied`
v3, `.reverted` v2), built by the reports producer itself."""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from app.modules.chats.application.mappers.moderation_event_mapper import (
    parse_applied,
    parse_reverted,
)
from app.modules.chats.domain.rules.message_moderation import MessageModerationKind
from app.modules.reports.domain.entities import ModerationActionRecord, NewModerationAction
from app.modules.reports.domain.enums import ActionType, ActorKind, LiftReason, TargetType
from app.modules.reports.domain.events import (
    moderation_action_applied_event,
    moderation_action_reverted_event,
)

AT = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


def _action(
    action_type: ActionType, target_type: TargetType = TargetType.MESSAGE
) -> NewModerationAction:
    return NewModerationAction(
        id=uuid4(),
        case_id=uuid4(),
        group_id=None,
        actor_kind=ActorKind.STAFF,
        actor_staff_id=uuid4(),
        action_type=action_type,
        restriction_kind=None,
        target_type=target_type,
        target_id=uuid4(),
        subject_user_id=uuid4(),
        rule_code="P3",
        reason="Test reason.",
        severity=None,
        is_interim=False,
        is_suspected_minor=False,
        expected_target_state=None,
        review_round=None,
        restore_reason=None,
        age_check_due_at=None,
        starts_at=AT,
        ends_at=None,
        appeal_until=None,
        reverts_action_id=None,
        automated_decision_id=None,
        evidence_ref=None,
        authority_order_ref=None,
        police_report_ref=None,
        created_at=AT,
        applied_emitted_at=AT,
    )


def _record(action: NewModerationAction) -> ModerationActionRecord:
    return ModerationActionRecord(
        id=action.id,
        case_id=action.case_id,
        group_id=action.group_id,
        actor_kind=action.actor_kind,
        action_type=action.action_type,
        restriction_kind=action.restriction_kind,
        target_type=action.target_type,
        target_id=action.target_id,
        subject_user_id=action.subject_user_id,
        rule_code=action.rule_code,
        severity=action.severity,
        is_interim=action.is_interim,
        is_suspected_minor=action.is_suspected_minor,
        expected_target_state=action.expected_target_state,
        review_round=action.review_round,
        starts_at=action.starts_at,
        ends_at=action.ends_at,
        appeal_until=action.appeal_until,
        age_check_due_at=action.age_check_due_at,
        age_check_outcome=None,
        applied_emitted_at=action.applied_emitted_at,
        ended_emitted_at=None,
        is_reverted=False,
        created_at=action.created_at,
    )


def _wire(payload: Any) -> dict[str, Any]:
    """The payload as a subscriber receives it: ids and times as text."""
    return {key: _text(value) for key, value in payload.items()}


def _text(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if value is None or isinstance(value, (bool, int)):
        return value
    return str(value)


@pytest.mark.parametrize(
    ("action_type", "kind"),
    [
        (ActionType.HIDE_CONTENT, MessageModerationKind.HIDE),
        (ActionType.REMOVE_CONTENT, MessageModerationKind.REMOVE),
    ],
)
def test_an_applied_hide_or_removal_on_a_message_is_read(
    action_type: ActionType, kind: MessageModerationKind
) -> None:
    action = _action(action_type)

    command = parse_applied(_wire(moderation_action_applied_event(action, occurred_at=AT).payload))

    assert command is not None
    assert (command.action_id, command.message_id, command.action) == (
        action.id,
        action.target_id,
        kind,
    )
    assert (command.restores, command.case_id, command.at) == (False, action.case_id, AT)


@pytest.mark.parametrize(
    ("action_type", "target_type"),
    [
        (ActionType.HIDE_CONTENT, TargetType.EVENT),
        (ActionType.REMOVE_CONTENT, TargetType.PHOTO),
        (ActionType.WARN, TargetType.MESSAGE),
    ],
)
def test_other_actions_and_targets_are_ignored(
    action_type: ActionType, target_type: TargetType
) -> None:
    action = _action(action_type, target_type)

    assert (
        parse_applied(_wire(moderation_action_applied_event(action, occurred_at=AT).payload))
        is None
    )


def test_a_reverted_removal_on_a_message_is_a_restore() -> None:
    removal = _action(ActionType.REMOVE_CONTENT)
    restore = _action(ActionType.RESTORE)
    event = moderation_action_reverted_event(
        restore, _record(removal), lift_reason=LiftReason.MODERATOR_LIFTED, occurred_at=AT
    )

    command = parse_reverted(_wire(event.payload))

    assert command is not None
    assert (command.action_id, command.message_id) == (restore.id, removal.target_id)
    assert (command.action, command.restores, command.case_id) == (
        MessageModerationKind.REMOVE,
        True,
        None,
    )


def test_a_reverted_action_on_another_target_is_ignored() -> None:
    hide = _action(ActionType.HIDE_CONTENT, TargetType.EVENT)
    event = moderation_action_reverted_event(
        _action(ActionType.RESTORE),
        _record(hide),
        lift_reason=LiftReason.MODERATOR_LIFTED,
        occurred_at=AT,
    )

    assert parse_reverted(_wire(event.payload)) is None
