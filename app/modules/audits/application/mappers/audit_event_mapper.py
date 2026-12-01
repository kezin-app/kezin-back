"""The fields audits reads from the events it consumes (`_events.md`; `audits.md` §6.2).
Payload ids and times arrive as JSON text."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from app.modules.audits.application.dto import StaffLocked, StaffSignedIn, SystemModerationAction

_STAFF_ACTOR_KIND = "staff"
_SYSTEM_ACTOR_KIND = "system"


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


def _text(payload: Mapping[str, Any], key: str) -> str:
    value = payload[key]
    if not isinstance(value, str):
        raise ValueError(f"{key} must be a string")
    return value


def _optional_text(payload: Mapping[str, Any], key: str) -> str | None:
    return None if payload.get(key) is None else _text(payload, key)


def _flag(payload: Mapping[str, Any], key: str) -> bool:
    value = payload[key]
    if not isinstance(value, bool):
        raise ValueError(f"{key} must be a boolean")
    return value


def parse_staff_signed_in(outbox_id: UUID, payload: Mapping[str, Any]) -> StaffSignedIn:
    return StaffSignedIn(
        outbox_id=outbox_id,
        user_id=_uuid(payload, "user_id"),
        session_id=_uuid(payload, "session_id"),
        is_emergency=_flag(payload, "is_emergency"),
        at=_time(payload, "at"),
    )


def parse_staff_locked(outbox_id: UUID, payload: Mapping[str, Any]) -> StaffLocked:
    return StaffLocked(
        outbox_id=outbox_id,
        user_id=_uuid(payload, "user_id"),
        locked_until=_time(payload, "locked_until"),
        at=_time(payload, "at"),
    )


def parse_system_moderation_action(
    outbox_id: UUID, payload: Mapping[str, Any]
) -> SystemModerationAction | None:
    """`None` for a staff action (logged synchronously by the admin use case; admin-surface
    CR 14): its other fields are not read. Raises `KeyError` or `ValueError` for a system
    action without the v3 fields or for an unknown `actor_kind`; the delivery is then retried
    and dead-lettered, never written half."""
    actor_kind = _text(payload, "actor_kind")
    if actor_kind == _STAFF_ACTOR_KIND:
        return None
    if actor_kind != _SYSTEM_ACTOR_KIND:
        raise ValueError("actor_kind must be staff or system")
    return SystemModerationAction(
        outbox_id=outbox_id,
        action_id=_uuid(payload, "action_id"),
        case_id=_optional_uuid(payload, "case_id"),
        action_type=_text(payload, "action_type"),
        target_type=_text(payload, "target_type"),
        target_id=_uuid(payload, "target_id"),
        rule_code=_optional_text(payload, "rule_code"),
        severity=_text(payload, "severity"),
        occurred_at=_time(payload, "occurred_at"),
    )
