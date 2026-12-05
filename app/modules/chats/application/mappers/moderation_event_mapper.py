"""`reports.moderation_action.applied` v3 and `.reverted` v2 payloads to chats commands
(`_events.md`). Only target type `message` with `hide_content` or `remove_content` (or the
restore of one) concerns chats; anything else maps to None. Payload ids and times arrive as
text."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any, Final
from uuid import UUID

from app.modules.chats.application.dto import MessageModerationCommand
from app.modules.chats.domain.rules.message_moderation import MessageModerationKind

MESSAGE_TARGET: Final = "message"
_KINDS: Final = {kind.value: kind for kind in MessageModerationKind}


def _optional_uuid(value: object) -> UUID | None:
    return None if value is None else UUID(str(value))


def parse_applied(payload: Mapping[str, Any]) -> MessageModerationCommand | None:
    kind = _KINDS.get(str(payload.get("action_type")))
    if payload.get("target_type") != MESSAGE_TARGET or kind is None:
        return None
    return MessageModerationCommand(
        action_id=UUID(str(payload["action_id"])),
        message_id=UUID(str(payload["target_id"])),
        action=kind,
        restores=False,
        case_id=_optional_uuid(payload.get("case_id")),
        at=datetime.fromisoformat(str(payload["occurred_at"])),
    )


def parse_reverted(payload: Mapping[str, Any]) -> MessageModerationCommand | None:
    kind = _KINDS.get(str(payload.get("reverted_action_type")))
    if payload.get("target_type") != MESSAGE_TARGET or kind is None:
        return None
    return MessageModerationCommand(
        action_id=UUID(str(payload["action_id"])),
        message_id=UUID(str(payload["target_id"])),
        action=kind,
        restores=True,
        case_id=None,
        at=datetime.fromisoformat(str(payload["occurred_at"])),
    )
