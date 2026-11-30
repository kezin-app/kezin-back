import asyncio
import logging
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from app.common.contracts.audit import AuditAccessInput, AuditActor
from app.modules.audits.application.use_cases.record_access import RecordAccessUseCase
from tests.audits.fakes import FakeAccessRepository

NOW = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
STAFF = AuditActor("staff", uuid4(), "admin", uuid4(), True)


def _input(actor: AuditActor = STAFF, **fields: object) -> AuditAccessInput:
    values: dict[str, object] = {
        "actor": actor,
        "access_kind": "profile_view",
        "object_type": "user",
        "object_id": uuid4(),
        "reason": "complaint",
    }
    values.update(fields)
    return AuditAccessInput(**values)  # type: ignore[arg-type]


def test_an_access_entry_keeps_the_actor_and_expires_after_twelve_months() -> None:
    async def scenario() -> None:
        repository = FakeAccessRepository()
        case_id = uuid4()

        entry_id = await RecordAccessUseCase(repository, clock=lambda: NOW).execute(
            _input(case_id=case_id, details={"audience": "staff"})
        )

        (entry,) = repository.entries
        assert entry.id == entry_id
        assert (entry.actor_id, entry.actor_role, entry.is_emergency) == (
            STAFF.actor_id,
            "admin",
            True,
        )
        assert (entry.access_kind, entry.reason, entry.case_id) == (
            "profile_view",
            "complaint",
            case_id,
        )
        assert entry.occurred_at == NOW
        assert entry.purge_after == date(2027, 11, 30)
        assert entry.details == {"audience": "staff"}

    asyncio.run(scenario())


def test_the_clock_is_read_once() -> None:
    async def scenario() -> None:
        reads: list[datetime] = []

        def clock() -> datetime:
            reads.append(NOW)
            return NOW

        await RecordAccessUseCase(FakeAccessRepository(), clock=clock).execute(_input())

        assert len(reads) == 1

    asyncio.run(scenario())


def test_a_masked_phone_search_value_is_stored_masked(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def scenario() -> None:
        repository = FakeAccessRepository()

        with caplog.at_level(logging.ERROR):
            await RecordAccessUseCase(repository, clock=lambda: NOW).execute(
                _input(access_kind="phone_search", details={"searched": "+77011234567"})
            )

        assert repository.entries[0].details == {"searched": "+7******4567"}
        assert "audit_details_phone_masked" in caplog.text
        assert "77011234567" not in caplog.text

    asyncio.run(scenario())


def test_a_system_actor_cannot_record_an_access() -> None:
    async def scenario() -> None:
        repository = FakeAccessRepository()

        with pytest.raises(ValueError):
            await RecordAccessUseCase(repository, clock=lambda: NOW).execute(
                _input(AuditActor("system", None, None, None, False))
            )

        assert repository.entries == []

    asyncio.run(scenario())
