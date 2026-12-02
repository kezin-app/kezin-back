"""The fields media reads from the users events (`_events.md`; media.md §6.2). Payload ids and
times arrive as JSON text."""

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from app.modules.media.application.dto import EraseUserMedia, ReleaseMediaHold
from app.modules.media.domain.rules.legal_holds import HELD_MODULE


def _uuid(payload: Mapping[str, Any], key: str) -> UUID:
    value = payload[key]
    if not isinstance(value, str):
        raise ValueError(f"{key} must be a uuid string")
    return UUID(value)


def _ids(value: Any) -> list[UUID]:
    if not isinstance(value, list):
        raise ValueError("object_ids must be a list")
    return [UUID(item) for item in value if isinstance(item, str)]


def parse_user_deleted(payload: Mapping[str, Any]) -> EraseUserMedia:
    """Only `held_scopes` items of module `media` hold images; an item without ids holds every
    image of the user."""
    held_ids: set[UUID] = set()
    held_all = False
    scopes = payload["held_scopes"]
    if not isinstance(scopes, list):
        raise ValueError("held_scopes must be a list")
    for scope in scopes:
        if not isinstance(scope, Mapping) or scope.get("module") != HELD_MODULE:
            continue
        ids = _ids(scope.get("object_ids", []))
        if ids:
            held_ids.update(ids)
        else:
            held_all = True
    return EraseUserMedia(
        user_id=_uuid(payload, "user_id"), held_ids=frozenset(held_ids), held_all=held_all
    )


def parse_legal_hold_released(payload: Mapping[str, Any]) -> ReleaseMediaHold | None:
    """`None` for a hold of another module: its other fields are not read."""
    if payload.get("module") != HELD_MODULE:
        return None
    ids = _ids(payload.get("object_ids", []))
    return ReleaseMediaHold(
        user_id=_uuid(payload, "user_id"), media_ids=frozenset(ids), all_media=not ids
    )
