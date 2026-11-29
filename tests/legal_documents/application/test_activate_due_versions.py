import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.common.events.envelope import DomainEvent
from app.modules.legal_documents.application.use_cases.activate_due_versions import (
    ActivateDueVersionsUseCase,
)
from app.modules.legal_documents.domain.entities import VersionRow

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


class Store:
    """In-memory versions shared by every session; records the write order."""

    def __init__(self, rows: list[VersionRow]) -> None:
        self.rows = {row.id: row for row in rows}
        self.calls: list[str] = []
        self.fail_for: set[str] = set()

    def of_type(self, document_type: str) -> list[VersionRow]:
        return [row for row in self.rows.values() if row.document_type == document_type]


class RepositoryFake:
    def __init__(self, store: Store) -> None:
        self._store = store

    async def list_due_types(self, now: datetime) -> list[str]:
        return sorted(
            {
                row.document_type
                for row in self._store.rows.values()
                if row.status == "announced" and row.effective_at and row.effective_at <= now
            }
        )

    async def lock_type(self, document_type: str) -> list[VersionRow]:
        self._store.calls.append(f"lock:{document_type}")
        if document_type in self._store.fail_for:
            raise RuntimeError("synthetic failure")
        return [row for row in self._store.of_type(document_type) if row.status != "superseded"]

    async def supersede(self, version_id: UUID, at: datetime) -> None:
        self._store.calls.append("supersede")
        row = self._store.rows[version_id]
        self._store.rows[version_id] = VersionRow(
            row.id,
            row.document_type,
            row.version,
            "superseded",
            row.requires_reconsent,
            row.effective_at,
        )

    async def make_effective(self, version_id: UUID) -> None:
        self._store.calls.append("effective")
        row = self._store.rows[version_id]
        self._store.rows[version_id] = VersionRow(
            row.id,
            row.document_type,
            row.version,
            "effective",
            row.requires_reconsent,
            row.effective_at,
        )


class OutboxSpy:
    def __init__(self, store: Store) -> None:
        self._store = store
        self.events: list[DomainEvent] = []

    async def emit(self, event: DomainEvent) -> Any:
        self._store.calls.append("emit")
        self.events.append(event)

    async def request_job(self, request: Any) -> UUID:
        raise AssertionError("no job request expected")


class UnitOfWorkSpy:
    def __init__(self, store: Store) -> None:
        self._store = store

    async def commit(self) -> None:
        self._store.calls.append("commit")

    async def rollback(self) -> None:
        self._store.calls.append("rollback")


def _row(document_type: str, version: str, status: str, due: bool = True) -> VersionRow:
    when = NOW - timedelta(minutes=1) if due else NOW + timedelta(days=1)
    return VersionRow(uuid4(), document_type, version, status, True, when)


def _run(store: Store) -> tuple[Any, OutboxSpy]:
    outbox = OutboxSpy(store)
    clock_reads: list[int] = []

    def clock() -> datetime:
        clock_reads.append(1)
        return NOW

    @asynccontextmanager
    async def new_session() -> Any:
        yield object()

    use_case = ActivateDueVersionsUseCase(
        RepositoryFake(store),
        new_session,
        repository_for=lambda _session: RepositoryFake(store),
        outbox_for=lambda _session: outbox,
        unit_of_work_for=lambda _session: UnitOfWorkSpy(store),
        clock=clock,
    )
    result = asyncio.run(use_case.execute())
    assert len(clock_reads) == 1
    return result, outbox


def test_the_old_version_is_superseded_before_the_new_one_is_effective_then_the_event_then_commit() -> (
    None
):
    old = _row("privacy_policy", "1.0", "effective")
    new = _row("privacy_policy", "1.1", "announced")
    store = Store([old, new])

    result, outbox = _run(store)

    assert (result.activated, result.failed) == (1, 0)
    assert store.calls == ["lock:privacy_policy", "supersede", "effective", "emit", "commit"]
    assert store.rows[old.id].status == "superseded" and store.rows[new.id].status == "effective"
    payload = outbox.events[0].payload
    assert (payload["version"], payload["superseded_version"]) == ("1.1", "1.0")
    assert payload["requires_reconsent"] is True


def test_a_type_without_an_effective_version_emits_a_null_superseded_version() -> None:
    store = Store([_row("organizer_terms", "1.0", "announced")])

    _, outbox = _run(store)

    assert outbox.events[0].payload["superseded_version"] is None


def test_nothing_due_means_no_work_and_a_second_run_finds_nothing() -> None:
    store = Store(
        [
            _row("privacy_policy", "1.0", "effective"),
            _row("privacy_policy", "1.1", "announced", due=False),
        ]
    )
    first, _ = _run(store)
    assert (first.activated, store.calls) == (0, [])

    store = Store(
        [_row("privacy_policy", "1.0", "effective"), _row("privacy_policy", "1.1", "announced")]
    )
    _run(store)
    again, outbox = _run(store)
    assert (again.activated, outbox.events) == (0, [])


def test_one_failing_type_does_not_stop_the_others() -> None:
    store = Store(
        [
            _row("community_rules", "1.0", "effective"),
            _row("community_rules", "1.1", "announced"),
            _row("privacy_policy", "1.0", "effective"),
            _row("privacy_policy", "1.1", "announced"),
        ]
    )
    store.fail_for.add("community_rules")

    result, outbox = _run(store)

    assert (result.activated, result.failed) == (1, 1)
    assert [event.payload["document_type"] for event in outbox.events] == ["privacy_policy"]
    assert "rollback" in store.calls
