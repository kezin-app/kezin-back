"""Typed reads of outbox payload fields (JSON values) for the projection subscribers."""


from collections.abc import Mapping
from datetime import date, datetime
from typing import Any
from uuid import UUID


def uuid_of(payload: Mapping[str, Any], key: str) -> UUID:
    return UUID(str(payload[key]))


def optional_uuid_of(payload: Mapping[str, Any], key: str) -> UUID | None:
    value = payload.get(key)
    return None if value is None else UUID(str(value))


def time_of(payload: Mapping[str, Any], key: str) -> datetime:
    return datetime.fromisoformat(str(payload[key]))


def date_of(payload: Mapping[str, Any], key: str) -> date:
    return date.fromisoformat(str(payload[key]))


def optional_time_of(payload: Mapping[str, Any], key: str) -> datetime | None:
    value = payload.get(key)
    return None if value is None else datetime.fromisoformat(str(value))


def optional_str_of(payload: Mapping[str, Any], key: str) -> str | None:
    value = payload.get(key)
    return None if value is None else str(value)
