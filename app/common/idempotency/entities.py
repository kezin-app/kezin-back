from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID


class IdempotencyState(StrEnum):
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"


@dataclass(frozen=True, slots=True)
class IdempotencyIdentity:
    scope: str
    principal_id: UUID
    key: UUID


@dataclass(frozen=True, slots=True)
class IdempotencyClaim:
    """The key row this request inserted as `in_progress` in its own transaction."""

    identity: IdempotencyIdentity
    created_at: datetime


@dataclass(frozen=True, slots=True)
class IdempotencyRecord:
    request_hash: str
    state: str
    response_status: int | None
    response_body: Any


@dataclass(frozen=True, slots=True)
class StoredResponse:
    status_code: int
    body: Any
