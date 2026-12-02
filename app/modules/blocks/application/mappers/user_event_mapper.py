"""Reads the payloads of the users events blocks consumes (`_events.md`). Ids and times arrive
as text; a malformed payload raises ValueError, so the delivery is retried and dead-lettered."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from app.modules.blocks.application.dto import UserDeletedDto, UserMergedDto


def parse_user_deleted(payload: Mapping[str, Any], *, aggregate_id: UUID) -> UserDeletedDto:
    """`users.user.deleted` v2; `user_id` must be the envelope's `aggregate_id`."""
    user_id = _uuid(payload.get("user_id"), "users.user.deleted", "user_id")
    if user_id != aggregate_id:
        raise ValueError("users.user.deleted: user_id is not the aggregate_id")
    return UserDeletedDto(
        user_id=user_id,
        deleted_at=_datetime(payload.get("deleted_at"), "users.user.deleted", "deleted_at"),
    )


def parse_user_merged(payload: Mapping[str, Any], *, aggregate_id: UUID) -> UserMergedDto:
    """`users.user.merged` v1; `user_id` (the provisional account) is the `aggregate_id`."""
    user_id = _uuid(payload.get("user_id"), "users.user.merged", "user_id")
    if user_id != aggregate_id:
        raise ValueError("users.user.merged: user_id is not the aggregate_id")
    return UserMergedDto(
        user_id=user_id,
        merged_into_user_id=_uuid(
            payload.get("merged_into_user_id"), "users.user.merged", "merged_into_user_id"
        ),
    )


def _uuid(value: object, event: str, field: str) -> UUID:
    if not isinstance(value, str):
        raise ValueError(f"{event}: {field} must be a uuid string")
    return UUID(value)


def _datetime(value: object, event: str, field: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{event}: {field} must be a timestamp string")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError(f"{event}: {field} must carry a time zone")
    return parsed
