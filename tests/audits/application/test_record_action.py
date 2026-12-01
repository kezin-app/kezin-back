import asyncio
import logging
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.common.contracts.audit import AuditActionInput, AuditActor
from app.modules.audits.application.use_cases.record_action import RecordActionUseCase
from app.modules.audits.domain.events import EMERGENCY_ACTION_RECORDED
from app.modules.audits.domain.rules.entry_hash import compute_entry_hash
from tests.audits.fakes import FakeActionRepository, FakeOutbox

NOW = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
STAFF = AuditActor("staff", uuid4(), "moderator", uuid4(), False)
EMERGENCY = AuditActor("staff", uuid4(), "super_admin", uuid4(), True)


def _input(actor: AuditActor = STAFF, **fields: object) -> AuditActionInput:
    values: dict[str, object] = {
        "actor": actor,
        "action": "users.user.suspend",
        "module": "users",
        "object_type": "user",
        "object_id": uuid4(),
    }
    values.update(fields)
    return AuditActionInput(**values)  # type: ignore[arg-type]


def _use_case(
    repository: FakeActionRepository,
    outbox: FakeOutbox,
    clock: object = lambda: NOW,
    request_id: str | None = "req-1",
) -> RecordActionUseCase:
    return RecordActionUseCase(
        repository,
        outbox,
        lambda: request_id,
        clock=clock,  # type: ignore[arg-type]
    )


def test_the_lock_is_taken_before_the_read_and_the_insert() -> None:
    async def scenario() -> None:
        calls: list[str] = []
        use_case = _use_case(FakeActionRepository(calls), FakeOutbox(calls))

        await use_case.execute(_input(EMERGENCY))

        assert calls == ["lock", "read", "insert", "emit"]

    asyncio.run(scenario())


def test_entries_form_a_chain_from_an_empty_log() -> None:
    async def scenario() -> None:
        repository = FakeActionRepository()
        use_case = _use_case(repository, FakeOutbox())

        first_id = await use_case.execute(_input())
        second_id = await use_case.execute(_input())

        (first, first_prev, first_hash), (second, second_prev, second_hash) = repository.entries
        assert (first.id, second.id) == (first_id, second_id)
        assert first_prev is None
        assert first_hash == compute_entry_hash(None, first)
        assert second_prev == first_hash
        assert second_hash == compute_entry_hash(first_hash, second)

    asyncio.run(scenario())


def test_the_entry_carries_the_actor_the_request_id_and_one_clock_read() -> None:
    async def scenario() -> None:
        reads: list[datetime] = []

        def clock() -> datetime:
            reads.append(NOW)
            return NOW

        repository = FakeActionRepository()
        await _use_case(repository, FakeOutbox(), clock=clock).execute(
            _input(case_id=uuid4(), rule_code="P1", reason="repeated", details={"days": 3})
        )

        entry = repository.entries[0][0]
        assert len(reads) == 1
        assert entry.occurred_at == NOW
        assert (entry.actor_kind, entry.actor_id, entry.actor_role) == (
            "staff",
            STAFF.actor_id,
            "moderator",
        )
        assert entry.session_id == STAFF.session_id
        assert entry.request_id == "req-1"
        assert (entry.rule_code, entry.reason, entry.details) == ("P1", "repeated", {"days": 3})

    asyncio.run(scenario())


def test_an_emergency_action_emits_the_event_with_the_contract_payload() -> None:
    async def scenario() -> None:
        outbox = FakeOutbox()
        repository = FakeActionRepository()
        object_id = uuid4()

        entry_id = await _use_case(repository, outbox).execute(
            _input(EMERGENCY, object_id=object_id)
        )

        (event,) = outbox.events
        assert event.name == EMERGENCY_ACTION_RECORDED
        assert event.version == 1
        assert event.aggregate_id == entry_id
        assert event.payload == {
            "entry_id": entry_id,
            "actor_id": EMERGENCY.actor_id,
            "action": "users.user.suspend",
            "object_type": "user",
            "object_id": object_id,
            "occurred_at": NOW,
        }

    asyncio.run(scenario())


def test_a_normal_action_and_a_system_action_emit_nothing() -> None:
    async def scenario() -> None:
        outbox = FakeOutbox()
        use_case = _use_case(FakeActionRepository(), outbox)

        await use_case.execute(_input())
        await use_case.execute(_input(AuditActor("system", None, None, None, False)))

        assert outbox.events == []

    asyncio.run(scenario())


def test_a_phone_number_in_details_is_masked_and_logged_without_its_value(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def scenario() -> None:
        repository = FakeActionRepository()

        with caplog.at_level(logging.ERROR):
            await _use_case(repository, FakeOutbox()).execute(
                _input(details={"phone": "+77011234567"})
            )

        assert repository.entries[0][0].details == {"phone": "+7******4567"}
        assert "audit_details_phone_masked" in caplog.text
        assert "77011234567" not in caplog.text

    asyncio.run(scenario())


def test_a_malformed_actor_writes_nothing() -> None:
    async def scenario() -> None:
        repository = FakeActionRepository()

        with pytest.raises(ValueError):
            await _use_case(repository, FakeOutbox()).execute(
                _input(AuditActor("staff", None, None, None, False))
            )

        assert repository.calls == []

    asyncio.run(scenario())


def test_the_clock_is_read_after_the_chain_lock() -> None:
    calls: list[str] = []

    def clock() -> datetime:
        calls.append("clock")
        return NOW

    use_case = _use_case(FakeActionRepository(calls), FakeOutbox(calls), clock=clock)

    asyncio.run(use_case.execute(_input()))

    assert calls == ["lock", "clock", "read", "insert"]
