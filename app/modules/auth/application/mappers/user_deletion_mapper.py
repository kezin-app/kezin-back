"""Reads the payload of `users.user.deleted` v2 (`_events.md`). Ids arrive as text."""

from collections.abc import Mapping
from typing import Any, Final
from uuid import UUID

from app.modules.auth.application.dto import UserDeletionDto

AUTH_HOLD_MODULE: Final = "auth"


def parse_user_deletion(payload: Mapping[str, Any], *, aggregate_id: UUID) -> UserDeletionDto:
    """A malformed payload, or a `user_id` that is not the envelope's `aggregate_id` (the user
    id for `users.user.*`), raises ValueError, so the delivery is retried and dead-lettered."""
    user_id = _uuid(payload.get("user_id"), "user_id")
    if user_id != aggregate_id:
        raise ValueError("users.user.deleted: user_id is not the aggregate_id")
    held_scopes = payload.get("held_scopes")
    if not isinstance(held_scopes, list):
        raise ValueError("users.user.deleted: held_scopes must be a list")
    kept: set[UUID] = set()
    for scope in held_scopes:
        if not isinstance(scope, Mapping):
            raise ValueError("users.user.deleted: a held scope must be an object")
        module = scope.get("module")
        if not isinstance(module, str):
            raise ValueError("users.user.deleted: a held scope's module must be a string")
        if module != AUTH_HOLD_MODULE:
            continue
        object_ids = scope.get("object_ids")
        if not isinstance(object_ids, list):
            raise ValueError("users.user.deleted: object_ids must be a list")
        kept.update(_uuid(value, "object_ids") for value in object_ids)
    return UserDeletionDto(user_id=user_id, kept_object_ids=frozenset(kept))


def _uuid(value: object, field: str) -> UUID:
    if not isinstance(value, str):
        raise ValueError(f"users.user.deleted: {field} must be a uuid string")
    return UUID(value)
