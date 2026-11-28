import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.application.use_cases.expire_data_exports import ExpireDataExportsUseCase
from app.modules.users.domain.entities import DataExport, DataExportsExpiry
from app.modules.users.domain.enums import DataExportStatus
from tests.users.fakes import (
    DataExportRepositoryFake,
    DataExportStorageFake,
    OutboxSpy,
    UnitOfWorkSpy,
    make_data_export,
)

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
USE_CASE_LOGGER = "app.modules.users.application.use_cases.expire_data_exports"


def _ready(link_ended_for: timedelta, *, user_id: UUID | None = None) -> DataExport:
    link_expires_at = NOW - link_ended_for
    export_id = uuid4()
    export = make_data_export(
        user_id=user_id,
        status=DataExportStatus.READY,
        ready_at=link_expires_at - timedelta(days=7),
        link_expires_at=link_expires_at,
        size_bytes=64,
    )
    return replace(export, id=export_id, object_key=f"exports/{export.user_id}/{export_id}.json")


class _Run:
    """One run over fakes: every export gets a session and a unit of work of its own."""

    def __init__(
        self,
        exports: DataExportRepositoryFake,
        storage: DataExportStorageFake,
        outbox: OutboxSpy,
        *,
        batch_size: int = 100,
    ) -> None:
        self.listing = UnitOfWorkSpy()
        self.sessions: list[object] = []
        self.units: list[UnitOfWorkSpy] = []

        @asynccontextmanager
        async def new_session() -> AsyncIterator[AsyncSession]:
            session = object()
            self.sessions.append(session)
            yield cast(AsyncSession, session)

        def unit_of_work_for(_session: AsyncSession) -> UnitOfWorkSpy:
            unit = UnitOfWorkSpy()
            self.units.append(unit)
            return unit

        self.use_case = ExpireDataExportsUseCase(
            exports,
            self.listing,
            new_session,
            storage,
            exports_for=lambda _session: exports,
            outbox_for=lambda _session: outbox,
            unit_of_work_for=unit_of_work_for,
            clock=lambda: NOW,
            batch_size=batch_size,
        )

    def run(self) -> DataExportsExpiry:
        return asyncio.run(self.use_case.execute())


def _run(
    exports: DataExportRepositoryFake,
    storage: DataExportStorageFake,
    outbox: OutboxSpy,
    *,
    batch_size: int = 100,
) -> int:
    return _Run(exports, storage, outbox, batch_size=batch_size).run().expired


def test_ready_exports_past_their_link_expire_and_lose_their_file() -> None:
    past = _ready(timedelta(hours=1))
    at_the_limit = _ready(timedelta(0))
    still_valid = _ready(timedelta(hours=-1))
    preparing = make_data_export()
    exports = DataExportRepositoryFake(past, at_the_limit, still_valid, preparing)
    storage, outbox = DataExportStorageFake(), OutboxSpy()
    for export in (past, at_the_limit, still_valid):
        assert export.object_key is not None
        storage.objects[export.object_key] = (b"{}", "application/json")

    expired = _run(exports, storage, outbox)

    assert expired == 2
    for export in (past, at_the_limit):
        stored = exports.exports[export.id]
        assert (stored.status, stored.object_key) == (DataExportStatus.EXPIRED, None)
        # The request keeps its history.
        assert (stored.ready_at, stored.link_expires_at) == (
            export.ready_at,
            export.link_expires_at,
        )
    assert sorted(storage.deleted) == sorted(
        key for key in (past.object_key, at_the_limit.object_key) if key is not None
    )
    assert list(storage.objects) == [still_valid.object_key]
    assert exports.exports[still_valid.id] == still_valid
    assert exports.exports[preparing.id] == preparing
    assert [(event.name, event.aggregate_id) for event in outbox.events] == [
        ("users.export.expired", past.id),
        ("users.export.expired", at_the_limit.id),
    ]
    assert outbox.events[0].payload == {
        "export_id": past.id,
        "request_id": past.id,
        "user_id": past.user_id,
        "at": NOW,
    }


def test_every_batch_is_processed() -> None:
    due = [_ready(timedelta(hours=hours)) for hours in range(1, 6)]
    exports, storage, outbox = DataExportRepositoryFake(*due), DataExportStorageFake(), OutboxSpy()

    assert _run(exports, storage, outbox, batch_size=2) == 5
    assert len(outbox.events) == len(storage.deleted) == 5


def test_a_rerun_finds_nothing_left() -> None:
    exports = DataExportRepositoryFake(_ready(timedelta(hours=1)))
    storage, outbox = DataExportStorageFake(), OutboxSpy()

    assert _run(exports, storage, outbox) == 1
    assert _run(exports, storage, outbox) == 0
    assert len(outbox.events) == 1


def test_a_failing_delete_leaves_that_export_and_the_others_are_expired(
    caplog: pytest.LogCaptureFixture,
) -> None:
    first, broken, last = (_ready(timedelta(hours=hours)) for hours in (3, 2, 1))
    exports = DataExportRepositoryFake(first, broken, last)
    assert broken.object_key is not None
    storage, outbox = DataExportStorageFake(failing_keys={broken.object_key}), OutboxSpy()
    run = _Run(exports, storage, outbox)

    with caplog.at_level(logging.INFO, logger=USE_CASE_LOGGER):
        outcome = run.run()

    assert (outcome.expired, outcome.failed) == (2, 1)
    assert exports.exports[broken.id] == broken
    assert exports.exports[first.id].status is DataExportStatus.EXPIRED
    assert exports.exports[last.id].status is DataExportStatus.EXPIRED
    assert [event.aggregate_id for event in outbox.events] == [first.id, last.id]
    # One session and one transaction per export: two committed, the failing one rolled back.
    assert len(run.sessions) == len(run.units) == 3
    assert [(unit.commits, unit.rollbacks) for unit in run.units] == [(1, 0), (0, 1), (1, 0)]
    assert run.listing.rollbacks == 1
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert [record.getMessage().split()[0] for record in errors] == ["data_export_expiry_failed"]
    assert f"export_id={broken.id}" in errors[0].getMessage()
    (summary,) = [r for r in caplog.records if r.getMessage().startswith("users_data_exports_")]
    assert (summary.levelno, summary.getMessage()) == (
        logging.WARNING,
        "users_data_exports_expired expired=2 failed=1",
    )


def test_the_next_run_expires_the_export_whose_delete_failed() -> None:
    export = _ready(timedelta(hours=1))
    exports, outbox = DataExportRepositoryFake(export), OutboxSpy()
    assert export.object_key is not None

    broken = _Run(exports, DataExportStorageFake(failing_keys={export.object_key}), outbox)
    assert broken.run().failed == 1
    assert _run(exports, DataExportStorageFake(), outbox) == 1
    assert exports.exports[export.id].status is DataExportStatus.EXPIRED


def test_a_failure_in_a_full_batch_does_not_stop_the_listing() -> None:
    due = [_ready(timedelta(hours=hours)) for hours in range(1, 6)]
    exports, outbox = DataExportRepositoryFake(*due), OutboxSpy()
    broken_key = due[0].object_key
    assert broken_key is not None

    outcome = _Run(
        exports, DataExportStorageFake(failing_keys={broken_key}), outbox, batch_size=2
    ).run()

    assert (outcome.expired, outcome.failed) == (4, 1)


def test_an_export_already_expired_since_it_was_listed_is_skipped() -> None:
    export = _ready(timedelta(hours=1))
    exports, storage, outbox = (
        DataExportRepositoryFake(export),
        DataExportStorageFake(),
        OutboxSpy(),
    )
    run = _Run(exports, storage, outbox)
    original_lock = exports.lock

    async def lock_after_another_run(export_id: UUID) -> DataExport | None:
        await exports.mark_expired(export_id)
        return await original_lock(export_id)

    exports.lock = lock_after_another_run  # type: ignore[method-assign]

    outcome = run.run()

    assert (outcome.expired, outcome.failed) == (0, 0)
    assert storage.deleted == [] and outbox.events == []
