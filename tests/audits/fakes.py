"""In-memory stand-ins for the audits repositories and the outbox, for use case tests."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.common.events.envelope import DomainEvent, EventEnvelope
from app.common.events.jobs import JobRequest
from app.modules.audits.domain.entities import AccessEntryFields, ActionEntryFields


class FakeActionRepository:
    def __init__(self, calls: list[str] | None = None) -> None:
        self.calls = calls if calls is not None else []
        self.entries: list[tuple[ActionEntryFields, str | None, str]] = []

    async def lock_chain(self) -> None:
        self.calls.append("lock")

    async def latest_entry_hash(self) -> str | None:
        self.calls.append("read")
        return self.entries[-1][2] if self.entries else None

    async def add(
        self, entry: ActionEntryFields, *, prev_hash: str | None, entry_hash: str
    ) -> None:
        self.calls.append("insert")
        self.entries.append((entry, prev_hash, entry_hash))


class FakeAccessRepository:
    def __init__(self) -> None:
        self.entries: list[AccessEntryFields] = []

    async def add(self, entry: AccessEntryFields) -> None:
        self.entries.append(entry)


class FakeOutbox:
    def __init__(self, calls: list[str] | None = None) -> None:
        self.calls = calls if calls is not None else []
        self.events: list[DomainEvent] = []

    async def emit(self, event: DomainEvent) -> EventEnvelope:
        self.calls.append("emit")
        self.events.append(event)
        return EventEnvelope(
            outbox_id=uuid4(),
            name=event.name,
            version=event.version,
            occurred_at=datetime.now(UTC),
            aggregate_type=event.aggregate_type,
            aggregate_id=event.aggregate_id,
            aggregate_seq=1,
            payload=event.payload,
        )

    async def request_job(self, request: JobRequest) -> UUID:
        raise NotImplementedError
