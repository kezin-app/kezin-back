import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

EVENT_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")


def event_module(name: str) -> str:
    return name.split(".", 1)[0]


def event_aggregate_type(name: str) -> str:
    """The entity an event is about: the second segment of `<module>.<entity>.<past_verb>`."""
    return name.split(".")[1]


@dataclass(frozen=True)
class EventDefinition:
    """An event a module may emit. Declared by the emitting module, registered in `app/core`."""

    name: str
    version: int = 1


@dataclass(frozen=True)
class DomainEvent:
    """What a use case hands to the outbox. The store adds the rest of the envelope."""

    name: str
    aggregate_id: UUID
    payload: Mapping[str, Any] = field(default_factory=dict)
    version: int = 1

    @property
    def aggregate_type(self) -> str:
        return event_aggregate_type(self.name)


@dataclass(frozen=True)
class EventEnvelope:
    """An event as stored and as delivered. `outbox_id` is the subscribers' idempotency key."""

    outbox_id: UUID
    name: str
    version: int
    occurred_at: datetime
    aggregate_type: str
    aggregate_id: UUID
    aggregate_seq: int
    payload: Mapping[str, Any]
