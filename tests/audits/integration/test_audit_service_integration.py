"""`AuditService` over PostgreSQL (audits story 9.2; BRQ-13 R6, R7, A17, AC6, AC13; D-28).

The emergency event is delivered by the real worker to a test subscriber: the payload is what
the service emitted, not a hand-written one."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.audit import (
    AuditAccessInput,
    AuditActionInput,
    AuditActor,
    AuditService,
)
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.core.dependencies import build_audit_service, build_event_registry
from app.modules.audits.domain.entities import ActionEntryFields
from app.modules.audits.domain.events import EMERGENCY_ACTION_RECORDED
from app.modules.audits.domain.rules.entry_hash import compute_entry_hash
from app.modules.audits.domain.rules.retention import purge_after
from app.modules.audits.infrastructure.persistence.sqlalchemy_audit_action_repository import (
    SqlAlchemyAuditActionRepository,
)
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import (
    AuditAccessEntryModel,
    AuditActionEntryModel,
)
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
STAFF = AuditActor("staff", uuid4(), "moderator", uuid4(), False)
EMERGENCY = AuditActor("staff", uuid4(), "super_admin", uuid4(), True)
SYSTEM = AuditActor("system", None, None, None, False)


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


def _service() -> AuditService:
    return build_audit_service(build_event_registry())


def _action(actor: AuditActor = STAFF, **fields: Any) -> AuditActionInput:
    values: dict[str, Any] = {
        "actor": actor,
        "action": "users.user.suspend",
        "module": "users",
        "object_type": "user",
        "object_id": uuid4(),
    }
    values.update(fields)
    return AuditActionInput(**values)


def _access(actor: AuditActor = STAFF, **fields: Any) -> AuditAccessInput:
    values: dict[str, Any] = {
        "actor": actor,
        "access_kind": "profile_view",
        "object_type": "user",
        "object_id": uuid4(),
        "reason": "complaint",
    }
    values.update(fields)
    return AuditAccessInput(**values)


async def _record_and_commit(session_maker: SessionMaker, entry: AuditActionInput) -> UUID:
    async with session_maker() as session:
        entry_id = await _service().record_action(session, entry)
        await session.commit()
    return entry_id


async def _action_rows(session_maker: SessionMaker) -> list[AuditActionEntryModel]:
    async with session_maker() as session:
        result = await session.scalars(
            select(AuditActionEntryModel).order_by(AuditActionEntryModel.seq)
        )
        return list(result)


async def _count(session_maker: SessionMaker, table: str) -> int:
    async with session_maker() as session:
        return int((await session.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one())


def _assert_valid_chain(rows: list[AuditActionEntryModel]) -> None:
    previous_hash: str | None = None
    for row in rows:
        fields = ActionEntryFields(
            id=row.id,
            occurred_at=row.occurred_at,
            actor_kind=row.actor_kind,
            actor_id=row.actor_id,
            actor_role=row.actor_role,
            session_id=row.session_id,
            is_emergency=row.is_emergency,
            action=row.action,
            module=row.module,
            object_type=row.object_type,
            object_id=row.object_id,
            case_id=row.case_id,
            rule_code=row.rule_code,
            reason=row.reason,
            evidence_ref=row.evidence_ref,
            authority_order_ref=row.authority_order_ref,
            details=row.details,
            request_id=row.request_id,
        )
        assert row.prev_hash == previous_hash
        assert row.entry_hash == compute_entry_hash(previous_hash, fields)
        previous_hash = row.entry_hash


@_async_test
async def test_an_action_is_stored_with_its_columns_and_starts_the_chain(
    integration_session_maker: SessionMaker,
) -> None:
    case_id, object_id = uuid4(), uuid4()

    entry_id = await _record_and_commit(
        integration_session_maker,
        _action(
            object_id=object_id,
            case_id=case_id,
            rule_code="P3",
            reason="repeated reports",
            evidence_ref="case/1",
            authority_order_ref="order-7",
            details={"days": 3, "nested": {"flag": True}},
        ),
    )

    (row,) = await _action_rows(integration_session_maker)
    assert row.id == entry_id
    assert (row.actor_kind, row.actor_id, row.actor_role) == ("staff", STAFF.actor_id, "moderator")
    assert (row.session_id, row.is_emergency) == (STAFF.session_id, False)
    assert (row.action, row.module, row.object_type, row.object_id) == (
        "users.user.suspend",
        "users",
        "user",
        object_id,
    )
    assert (row.case_id, row.rule_code, row.reason) == (case_id, "P3", "repeated reports")
    assert (row.evidence_ref, row.authority_order_ref) == ("case/1", "order-7")
    assert row.details == {"days": 3, "nested": {"flag": True}}
    assert row.prev_hash is None
    _assert_valid_chain([row])


@_async_test
async def test_a_system_action_has_no_actor_and_chains_to_the_previous_entry(
    integration_session_maker: SessionMaker,
) -> None:
    await _record_and_commit(integration_session_maker, _action())
    await _record_and_commit(
        integration_session_maker,
        _action(SYSTEM, action="auth.staff.locked", module="auth", object_type="staff_account"),
    )

    first, second = await _action_rows(integration_session_maker)
    assert (second.actor_kind, second.actor_id, second.actor_role) == ("system", None, None)
    assert second.prev_hash == first.entry_hash
    _assert_valid_chain([first, second])


@_async_test
async def test_a_rolled_back_caller_leaves_no_entry_and_no_event(
    integration_session_maker: SessionMaker,
) -> None:
    service = _service()

    async with integration_session_maker() as session:
        await service.record_action(session, _action(EMERGENCY))
        await service.record_access(session, _access(EMERGENCY))
        await session.rollback()

    assert await _count(integration_session_maker, "audit_action_entries") == 0
    assert await _count(integration_session_maker, "audit_access_entries") == 0
    assert await _count(integration_session_maker, "outbox_events") == 0


@_async_test
async def test_the_service_never_commits(integration_session_maker: SessionMaker) -> None:
    async with integration_session_maker() as session:
        await _service().record_action(session, _action(EMERGENCY))
        await _service().record_access(session, _access())
        async with integration_session_maker() as other:
            visible = (
                await other.execute(
                    text(
                        "SELECT (SELECT count(*) FROM audit_action_entries) "
                        "+ (SELECT count(*) FROM audit_access_entries) "
                        "+ (SELECT count(*) FROM outbox_events)"
                    )
                )
            ).scalar_one()
        assert visible == 0
        await session.commit()

    assert await _count(integration_session_maker, "audit_action_entries") == 1
    assert await _count(integration_session_maker, "audit_access_entries") == 1
    assert await _count(integration_session_maker, "outbox_events") == 1


@_async_test
async def test_a_database_error_propagates_and_writes_nothing(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        with pytest.raises(DBAPIError):
            await _service().record_action(session, _action(action="not-an-action"))
        await session.rollback()

    assert await _count(integration_session_maker, "audit_action_entries") == 0


@_async_test
async def test_twenty_concurrent_callers_produce_one_valid_chain(
    integration_session_maker: SessionMaker,
) -> None:
    ids = await asyncio.gather(
        *(
            _record_and_commit(
                integration_session_maker,
                _action(details={"n": number}, object_id=uuid4()),
            )
            for number in range(20)
        )
    )

    rows = await _action_rows(integration_session_maker)
    assert {row.id for row in rows} == set(ids)
    assert len({row.seq for row in rows}) == 20
    _assert_valid_chain(rows)


@_async_test
async def test_a_rolled_back_writer_between_two_commits_leaves_the_chain_valid(
    integration_session_maker: SessionMaker,
) -> None:
    await _record_and_commit(integration_session_maker, _action())
    async with integration_session_maker() as session:
        await _service().record_action(session, _action())
        await session.rollback()
    await _record_and_commit(integration_session_maker, _action())

    rows = await _action_rows(integration_session_maker)
    assert len(rows) == 2
    assert rows[1].seq - rows[0].seq >= 1
    _assert_valid_chain(rows)


@_async_test
async def test_a_phone_number_in_details_is_stored_masked(
    integration_session_maker: SessionMaker,
) -> None:
    await _record_and_commit(
        integration_session_maker, _action(details={"before": {"phone": "+77011234567"}})
    )
    async with integration_session_maker() as session:
        await _service().record_access(
            session, _access(access_kind="phone_search", details={"searched": "+77011234567"})
        )
        await session.commit()

    (action,) = await _action_rows(integration_session_maker)
    async with integration_session_maker() as session:
        access = (await session.scalars(select(AuditAccessEntryModel))).one()
    assert action.details == {"before": {"phone": "+7******4567"}}
    assert access.details == {"searched": "+7******4567"}
    _assert_valid_chain([action])


@_async_test
async def test_an_access_entry_is_stored_and_expires_twelve_months_after_its_almaty_day(
    integration_session_maker: SessionMaker,
) -> None:
    case_id, object_id = uuid4(), uuid4()
    async with integration_session_maker() as session:
        entry_id = await _service().record_access(
            session,
            _access(
                EMERGENCY,
                access_kind="case_view",
                object_type="report_case",
                object_id=object_id,
                case_id=case_id,
                details={"audience": "staff"},
            ),
        )
        await session.commit()

    async with integration_session_maker() as session:
        row = (await session.scalars(select(AuditAccessEntryModel))).one()
    assert row.id == entry_id
    assert (row.actor_id, row.actor_role, row.is_emergency) == (
        EMERGENCY.actor_id,
        "super_admin",
        True,
    )
    assert (row.access_kind, row.object_type, row.object_id, row.case_id) == (
        "case_view",
        "report_case",
        object_id,
        case_id,
    )
    assert row.reason == "complaint"
    assert row.details == {"audience": "staff"}
    assert row.purge_after == purge_after(row.occurred_at)
    assert 364 <= (row.purge_after - row.occurred_at.date()).days <= 367


@_async_test
async def test_the_repository_reads_the_latest_hash_by_seq(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        assert await SqlAlchemyAuditActionRepository(session).latest_entry_hash() is None

    await _record_and_commit(integration_session_maker, _action())
    await _record_and_commit(integration_session_maker, _action())

    rows = await _action_rows(integration_session_maker)
    async with integration_session_maker() as session:
        latest = await SqlAlchemyAuditActionRepository(session).latest_entry_hash()
    assert latest == rows[-1].entry_hash


@_async_test
async def test_the_chain_lock_is_held_until_the_callers_transaction_ends(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as holder, integration_session_maker() as waiter:
        await SqlAlchemyAuditActionRepository(holder).lock_chain()
        await waiter.execute(text("SET LOCAL lock_timeout = '200ms'"))

        with pytest.raises(DBAPIError):
            await SqlAlchemyAuditActionRepository(waiter).lock_chain()

        await waiter.rollback()
        await holder.rollback()
        await SqlAlchemyAuditActionRepository(waiter).lock_chain()
        await waiter.rollback()


class CollectingSubscriber(Subscriber):
    """Test-only consumer of the emergency event (the notifications epic owns the real one)."""

    name = "tests.emergency_collector"
    event_name = EMERGENCY_ACTION_RECORDED

    def __init__(self) -> None:
        self.events: list[EventEnvelope] = []

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        self.events.append(event)


@_async_test
async def test_an_emergency_action_reaches_a_consumer_through_the_real_worker(
    integration_session_maker: SessionMaker, integration_settings: Any
) -> None:
    object_id = uuid4()
    consumer = CollectingSubscriber()
    await _record_and_commit(integration_session_maker, _action())
    entry_id = await _record_and_commit(
        integration_session_maker, _action(EMERGENCY, action="users.user.ban", object_id=object_id)
    )
    async with OutboxHarness(
        integration_settings, events=build_event_registry(), subscribers=[consumer]
    ) as harness:

        async def delivered() -> bool:
            return bool(consumer.events) and await harness.queue_is_idle()

        await harness.run_until(delivered)

    (event,) = consumer.events
    (row,) = [row for row in await _action_rows(integration_session_maker) if row.is_emergency]
    assert (event.name, event.version, event.aggregate_type) == (
        EMERGENCY_ACTION_RECORDED,
        1,
        "emergency_action",
    )
    assert event.aggregate_id == entry_id
    assert dict(event.payload) == {
        "entry_id": str(entry_id),
        "actor_id": str(EMERGENCY.actor_id),
        "action": "users.user.ban",
        "object_type": "user",
        "object_id": str(object_id),
        "occurred_at": row.occurred_at.isoformat(),
    }


@_async_test
async def test_the_hash_survives_the_database_round_trip_of_unusual_values(
    integration_session_maker: SessionMaker,
) -> None:
    await _record_and_commit(
        integration_session_maker,
        _action(
            reason="Причина: тест",
            details={
                "bb": 1,
                "a": 2,
                "имя": "Алмата",
                "big": 12345678901234567890,
                "rows": [{"z": 1, "y": [None, ""]}, {}],
                "empty": "",
            },
        ),
    )
    await _record_and_commit(integration_session_maker, _action(details={}))

    _assert_valid_chain(await _action_rows(integration_session_maker))
