from typing import Protocol
from uuid import UUID

from app.common.events.envelope import DomainEvent, EventEnvelope
from app.common.events.jobs import JobRequest


class UnregisteredEventError(ValueError):
    def __init__(self, name: str, version: int) -> None:
        super().__init__(f"event {name} v{version} is not registered")
        self.name = name
        self.version = version


class InvalidJobRequestError(ValueError):
    pass


class EventOutbox(Protocol):
    """Records events and job requests in the caller's transaction.

    Nothing is committed and nothing is deferred here: the rows become visible to the worker
    when the caller commits and vanish when it rolls back. Payload and args values are stored
    as JSON: ids and times are converted to text, other non-JSON values raise
    `InvalidPayloadError`.
    """

    async def emit(self, event: DomainEvent) -> EventEnvelope: ...

    async def request_job(self, request: JobRequest) -> UUID: ...
