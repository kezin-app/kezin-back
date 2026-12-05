"""The fields events reads from the users and participations events (`_events.md`). Payload ids
and times arrive as JSON text; a malformed payload raises `KeyError` or `ValueError` and the
delivery is retried."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from app.modules.events.application.dto import OwnerStatusCommand, ParticipationEndedCommand


def _text(payload: Mapping[str, Any], key: str) -> str:
    value = payload[key]
    if not isinstance(value, str):
        raise ValueError(f"{key} must be a string")
    return value


def _flag(payload: Mapping[str, Any], key: str) -> bool:
    value = payload[key]
    if not isinstance(value, bool):
        raise ValueError(f"{key} must be a boolean")
    return value


def parse_status_changed(payload: Mapping[str, Any]) -> OwnerStatusCommand:
    case_id = payload.get("case_id")
    return OwnerStatusCommand(
        user_id=UUID(_text(payload, "user_id")),
        status=_text(payload, "status"),
        previous_status=_text(payload, "previous_status"),
        cause=_text(payload, "cause"),
        case_id=None if case_id is None else UUID(_text(payload, "case_id")),
    )


def parse_deletion_requested(payload: Mapping[str, Any]) -> UUID:
    return UUID(_text(payload, "user_id"))


def parse_participation_ended(payload: Mapping[str, Any]) -> ParticipationEndedCommand:
    return ParticipationEndedCommand(
        event_id=UUID(_text(payload, "event_id")),
        end_reason=_text(payload, "end_reason"),
        was_confirmed=_flag(payload, "was_confirmed"),
        after_organizer_change=_flag(payload, "after_organizer_change"),
        ended_at=datetime.fromisoformat(_text(payload, "ended_at")),
    )
