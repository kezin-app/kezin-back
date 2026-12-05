"""The fields events reads from the reports events (`_events.md`). Payload ids and times arrive
as JSON text. A parser returns `None` for an event events ignores (another target type or
action), without reading its other fields; a malformed actionable payload raises `KeyError` or
`ValueError` and the delivery is retried."""

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from app.common.localization.service import translate
from app.modules.events.application.dto import ModerationActionCommand, ModerationRevertCommand
from app.modules.events.domain.rules.moderation_actions import moderation_action_type

EVENT_TARGET = "event"


def _text(payload: Mapping[str, Any], key: str) -> str:
    value = payload[key]
    if not isinstance(value, str):
        raise ValueError(f"{key} must be a string")
    return value


def _optional_text(payload: Mapping[str, Any], key: str) -> str | None:
    value = payload.get(key)
    return None if value is None else _text(payload, key)


def parse_applied(payload: Mapping[str, Any]) -> ModerationActionCommand | None:
    if _text(payload, "target_type") != EVENT_TARGET:
        return None
    if moderation_action_type(_text(payload, "action_type")) is None:
        return None
    actor_kind = _text(payload, "actor_kind")
    if actor_kind not in {"staff", "system"}:
        raise ValueError("actor_kind must be staff or system")
    round_value = payload.get("review_round")
    case_id = _optional_text(payload, "case_id")
    return ModerationActionCommand(
        action_id=UUID(_text(payload, "action_id")),
        case_id=None if case_id is None else UUID(case_id),
        actor_kind="system" if actor_kind == "system" else "staff",
        action_type=_text(payload, "action_type"),
        event_id=UUID(_text(payload, "target_id")),
        expected_target_state=_optional_text(payload, "expected_target_state"),
        review_round=None if round_value is None else int(round_value),
        rule_code=_optional_text(payload, "rule_code"),
    )


def parse_reverted(payload: Mapping[str, Any]) -> ModerationRevertCommand | None:
    if _text(payload, "target_type") != EVENT_TARGET:
        return None
    if moderation_action_type(_text(payload, "reverted_action_type")) is None:
        return None
    return ModerationRevertCommand(
        action_id=UUID(_text(payload, "action_id")),
        reverted_action_id=UUID(_text(payload, "reverted_action_id")),
        reverted_action_type=_text(payload, "reverted_action_type"),
        event_id=UUID(_text(payload, "target_id")),
    )


def moderation_reason(rule_code: str | None) -> str:
    """The reason shown to the organizer. The reports payload never carries the moderator's
    text, so it is a fixed sentence naming the rule when there is one (spec gap, see the PR)."""
    text = translate("event_moderation_reason")
    return text if rule_code is None else f"{text} ({rule_code})"
