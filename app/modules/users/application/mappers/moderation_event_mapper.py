"""The fields users reads from the reports events (`_events.md`; users.md §6.2). Payload ids and
times arrive as JSON text."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from app.modules.users.application.dto import (
    AgeCheckDecision,
    ModerationActionApplied,
    ModerationHoldEnd,
)
from app.modules.users.domain.rules.moderation_holds import (
    ACCOUNT_TARGET_TYPE,
    hold_kind_for_action,
)


def _uuid(payload: Mapping[str, Any], key: str) -> UUID:
    value = payload[key]
    if not isinstance(value, str):
        raise ValueError(f"{key} must be a uuid string")
    return UUID(value)


def _optional_uuid(payload: Mapping[str, Any], key: str) -> UUID | None:
    return None if payload.get(key) is None else _uuid(payload, key)


def _time(payload: Mapping[str, Any], key: str) -> datetime:
    value = payload[key]
    if not isinstance(value, str):
        raise ValueError(f"{key} must be an ISO 8601 string")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError(f"{key} must carry a time zone")
    return parsed


def _optional_time(payload: Mapping[str, Any], key: str) -> datetime | None:
    return None if payload.get(key) is None else _time(payload, key)


def _text(payload: Mapping[str, Any], key: str) -> str:
    value = payload[key]
    if not isinstance(value, str):
        raise ValueError(f"{key} must be a string")
    return value


def parse_moderation_action_applied(payload: Mapping[str, Any]) -> ModerationActionApplied | None:
    """`None` for an action users ignores (not `suspend` or `ban`, or not on an account): its
    other fields are not read, so an odd id there never dead-letters. Raises `KeyError` or
    `ValueError` for an actionable payload without the v3 fields (or a malformed type field);
    the delivery is then retried and dead-lettered, never applied half."""
    action_type = _text(payload, "action_type")
    target_type = _text(payload, "target_type")
    if hold_kind_for_action(action_type, target_type) is None:
        return None
    rule_code = payload.get("rule_code")
    if rule_code is not None and not isinstance(rule_code, str):
        raise ValueError("rule_code must be a string or null")
    is_suspected_minor = payload["is_suspected_minor"]
    if not isinstance(is_suspected_minor, bool):
        raise ValueError("is_suspected_minor must be a boolean")
    return ModerationActionApplied(
        action_id=_uuid(payload, "action_id"),
        case_id=_optional_uuid(payload, "case_id"),
        action_type=action_type,
        target_type=target_type,
        target_id=_uuid(payload, "target_id"),
        rule_code=rule_code,
        is_suspected_minor=is_suspected_minor,
        starts_at=_time(payload, "starts_at"),
        ends_at=_optional_time(payload, "ends_at"),
        occurred_at=_time(payload, "occurred_at"),
    )


def parse_moderation_action_reverted(payload: Mapping[str, Any]) -> ModerationHoldEnd | None:
    """`reports.moderation_action.reverted` v2: the hold of `reverted_action_id` is released.
    `None` when the target is not an account (the other fields are not read)."""
    target_type = _text(payload, "target_type")
    if target_type != ACCOUNT_TARGET_TYPE:
        return None
    return ModerationHoldEnd(
        source_ref=_uuid(payload, "reverted_action_id"),
        target_type=target_type,
        target_id=_uuid(payload, "target_id"),
    )


def parse_moderation_action_ended(payload: Mapping[str, Any]) -> ModerationHoldEnd | None:
    """`reports.moderation_action.ended` v2: the hold of `action_id` is released. `None` when
    the target is not an account (the other fields are not read)."""
    target_type = _text(payload, "target_type")
    if target_type != ACCOUNT_TARGET_TYPE:
        return None
    return ModerationHoldEnd(
        source_ref=_uuid(payload, "action_id"),
        target_type=target_type,
        target_id=_uuid(payload, "target_id"),
    )


def parse_age_check(payload: Mapping[str, Any]) -> AgeCheckDecision:
    """`reports.age_check.expired` v1 and `confirmed` v1."""
    return AgeCheckDecision(
        action_id=_uuid(payload, "action_id"), user_id=_uuid(payload, "user_id")
    )
