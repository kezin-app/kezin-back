"""In-memory stand-ins for the audits repositories and the outbox, for use case tests."""

from datetime import UTC, date, datetime
from uuid import UUID, uuid4

from app.common.events.envelope import DomainEvent, EventEnvelope
from app.common.events.jobs import JobRequest
from app.modules.audits.domain.entities import (
    AccessEntryFields,
    ActionEntryFields,
    StoredActionEntry,
)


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
        self.purged_before: list[date] = []

    async def add(self, entry: AccessEntryFields) -> None:
        self.entries.append(entry)

    async def purge_expired(self, today: date) -> int:
        self.purged_before.append(today)
        kept = [entry for entry in self.entries if entry.purge_after >= today]
        deleted = len(self.entries) - len(kept)
        self.entries = kept
        return deleted


class FakeChainRepository:
    """Serves stored entries (in `seq` order) filtered like the SQL reader."""

    def __init__(self, entries: list[StoredActionEntry]) -> None:
        self.entries = entries
        self.windows: list[tuple[datetime, datetime]] = []

    async def entries_in_window(
        self, start: datetime, end: datetime, *, after_seq: int, limit: int
    ) -> list[StoredActionEntry]:
        self.windows.append((start, end))
        found = [
            entry
            for entry in self.entries
            if start <= entry.fields.occurred_at < end and entry.seq > after_seq
        ]
        return sorted(found, key=lambda entry: entry.seq)[:limit]

    async def entry_before(self, seq: int) -> StoredActionEntry | None:
        earlier = [entry for entry in self.entries if entry.seq < seq]
        return max(earlier, key=lambda entry: entry.seq, default=None)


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


class FakeStaffAlerts:
    def __init__(self) -> None:
        self.sent: list[dict[str, object]] = []

    async def send(
        self,
        session: object,
        alert_type: str,
        roles: object,
        object_type: str | None,
        object_id: UUID | None,
        params: object,
    ) -> None:
        self.sent.append(
            {
                "alert_type": alert_type,
                "roles": tuple(roles),  # type: ignore[call-overload]
                "object_type": object_type,
                "object_id": object_id,
                "params": dict(params),  # type: ignore[call-overload]
            }
        )
