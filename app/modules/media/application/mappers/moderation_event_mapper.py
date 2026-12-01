"""The fields media reads from the reports events (`_events.md`; media.md §6.2). Payload ids and
times arrive as JSON text. A parser returns `None` for an event media ignores (another target
type or action), without reading its other fields, so an odd id there never dead-letters; a
malformed actionable payload raises `KeyError` or `ValueError` and the delivery is retried."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from app.modules.media.application.dto import HideMedia, RemoveMedia, RestoreMedia
from app.modules.media.domain.rules.moderation_targets import is_hide_action, is_media_target


def _text(payload: Mapping[str, Any], key: str) -> str:
    value = payload[key]
    if not isinstance(value, str):
        raise ValueError(f"{key} must be a string")
    return value


def _uuid(payload: Mapping[str, Any], key: str) -> UUID:
    return UUID(_text(payload, key))


def _time(payload: Mapping[str, Any], key: str) -> datetime:
    parsed = datetime.fromisoformat(_text(payload, key))
    if parsed.tzinfo is None:
        raise ValueError(f"{key} must carry a time zone")
    return parsed


def parse_hide(payload: Mapping[str, Any]) -> HideMedia | None:
    if not is_media_target(_text(payload, "target_type")) or not is_hide_action(
        _text(payload, "action_type")
    ):
        return None
    return HideMedia(
        media_id=_uuid(payload, "target_id"),
        action_id=_uuid(payload, "action_id"),
        occurred_at=_time(payload, "occurred_at"),
        appeal_until=None
        if payload.get("appeal_until") is None
        else _time(payload, "appeal_until"),
    )


def parse_restore(payload: Mapping[str, Any]) -> RestoreMedia | None:
    if not is_media_target(_text(payload, "target_type")) or not is_hide_action(
        _text(payload, "reverted_action_type")
    ):
        return None
    return RestoreMedia(
        media_id=_uuid(payload, "target_id"),
        reverted_action_id=_uuid(payload, "reverted_action_id"),
        occurred_at=_time(payload, "occurred_at"),
    )


def parse_finalize(payload: Mapping[str, Any]) -> RemoveMedia | None:
    if not is_media_target(_text(payload, "target_type")) or not is_hide_action(
        _text(payload, "action_type")
    ):
        return None
    return RemoveMedia(media_id=_uuid(payload, "target_id"), action_id=_uuid(payload, "action_id"))


def parse_purged_media_ids(payload: Mapping[str, Any]) -> tuple[UUID, ...]:
    value = payload["media_ids"]
    if not isinstance(value, list):
        raise ValueError("media_ids must be a list")
    return tuple(UUID(item) for item in value if isinstance(item, str))
