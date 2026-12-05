"""Audit jobs on PostgreSQL with the real worker (audits story 9.4; BRQ-13 R6, R7; D-28).

Tampering uses `session_replication_role = replica` (superuser only), the same privileged path
the test harness uses to reset the audit tables; the application role cannot do it.
"""

import asyncio
import functools
import logging
from collections.abc import Callable, Collection, Coroutine, Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.contracts.accounts import StaffRole
from app.common.contracts.audit import AuditAccessInput, AuditActionInput, AuditActor
from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.core.outbox.store import OutboxStore
from app.modules.audits.application.jobs import (
    PURGE_ACCESS_LOG_JOB_NAME,
    VERIFY_CHAIN_JOB_NAME,
    verify_chain_job,
)
from app.modules.audits.infrastructure.persistence.sqlalchemy_audit_access_repository import (
    SqlAlchemyAuditAccessRepository,
)
from app.modules.audits.infrastructure.persistence.sqlalchemy_audit_action_repository import (
    SqlAlchemyAuditActionRepository,
)
from app.modules.audits.infrastructure.persistence.sqlalchemy_audit_chain_repository import (
    SqlAlchemyAuditChainRepository,
)
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import (
    AuditAccessEntryModel,
    AuditActionEntryModel,
)
from app.modules.audits.public.audit_service import AuditsAuditService
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
STAFF = AuditActor("staff", uuid4(), "admin", uuid4(), False)
# Wednesday 2026-12-02, 23:30 UTC = Thursday 04:30 in Almaty: the run checks Wednesday (Almaty).
TICK = datetime(2026, 12, 2, 23, 30, tzinfo=UTC)
DAY_START = datetime(2026, 12, 1, 19, 0, tzinfo=UTC)  # Wednesday 00:00 in Almaty


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


def _service(moment: datetime) -> AuditsAuditService:
    events = build_event_registry()
    return AuditsAuditService(
        action_repository_for=SqlAlchemyAuditActionRepository,
        access_repository_for=SqlAlchemyAuditAccessRepository,
        outbox_for=lambda session: OutboxStore(session, events),
        request_id=lambda: None,
        clock=lambda: moment,
    )


def _harness(settings: Any) -> OutboxHarness:
    return OutboxHarness(
        settings,
        events=build_event_registry(),
        subscribers=build_subscribers(),
        jobs=build_module_jobs(),
    )


async def _record_action(maker: SessionMaker, moment: datetime, name: str = "suspend") -> UUID:
    async with maker() as session:
        entry_id = await _service(moment).record_action(
            session,
            AuditActionInput(
                actor=STAFF,
                action=f"users.user.{name}",
                module="users",
                object_type="user",
                object_id=uuid4(),
                details={"note": "ünï"},
            ),
        )
        await session.commit()
    return entry_id


async def _record_access(maker: SessionMaker, moment: datetime) -> UUID:
    async with maker() as session:
        entry_id = await _service(moment).record_access(
            session,
            AuditAccessInput(
                actor=STAFF,
                access_kind="profile_view",
                object_type="user",
                object_id=uuid4(),
                reason="complaint",
            ),
        )
        await session.commit()
    return entry_id


async def _ids(maker: SessionMaker, model: Any) -> set[UUID]:
    async with maker() as session:
        return set((await session.scalars(select(model.id))).all())


async def _privileged(maker: SessionMaker, statement: str, **parameters: Any) -> None:
    async with maker() as session:
        await session.execute(text("SET LOCAL session_replication_role = replica"))
        await session.execute(text(statement), parameters)
        await session.commit()


async def _run_job(settings: Any, name: str, tick: datetime) -> None:
    async with _harness(settings) as harness:
        await harness.runtime.job_app.tasks[name].defer_async(timestamp=int(tick.timestamp()))
        await harness.run_until_idle()
        assert await harness.count("outbox_dead_letters") == 0


async def _alerts(maker: SessionMaker) -> list[tuple[str, list[str], str | None, UUID | None]]:
    """The staff alerts the notifications module stored (story 20-12)."""
    async with maker() as session:
        rows = await session.execute(
            text(
                "SELECT alert_type, roles, object_type, object_id FROM notification_staff_alerts "
                "ORDER BY created_at"
            )
        )
        return [(row[0], list(row[1]), row[2], row[3]) for row in rows]


async def _seed_day(maker: SessionMaker) -> list[UUID]:
    await _record_action(maker, DAY_START - timedelta(hours=3), "before")
    ids = [await _record_action(maker, DAY_START + timedelta(hours=hours)) for hours in (1, 9, 20)]
    await _record_action(maker, DAY_START + timedelta(hours=25), "after")
    return ids


# --- audits.purge_access_log ----------------------------------------------------------------


@_async_test
async def test_the_purge_job_deletes_expired_access_entries_and_never_action_entries(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    maker = integration_session_maker
    # purge_after: 2025-11-30 (expired), 2025-12-02 (day of the run in Almaty is 2026-12-03,
    # so everything before it goes), 2026-12-03 (kept: not before today).
    expired = await _record_access(maker, datetime(2024, 11, 30, 10, tzinfo=UTC))
    also_expired = await _record_access(maker, datetime(2025, 12, 2, 10, tzinfo=UTC))
    kept = await _record_access(maker, datetime(2025, 12, 3, 10, tzinfo=UTC))
    fresh = await _record_access(maker, datetime(2026, 11, 1, 10, tzinfo=UTC))
    actions = {await _record_action(maker, datetime(2024, 1, 1, 10, tzinfo=UTC))}

    await _run_job(integration_settings, PURGE_ACCESS_LOG_JOB_NAME, TICK)

    remaining = await _ids(maker, AuditAccessEntryModel)
    assert remaining == {kept, fresh}
    assert not remaining & {expired, also_expired}
    assert await _ids(maker, AuditActionEntryModel) == actions


@_async_test
async def test_the_purge_setting_ends_with_the_purge_and_the_delete_is_refused_afterwards(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    entry = await _record_access(maker, datetime(2024, 1, 1, 10, tzinfo=UTC))
    survivor = await _record_access(maker, datetime(2026, 1, 1, 10, tzinfo=UTC))

    async with maker() as session:
        deleted = await SqlAlchemyAuditAccessRepository(session).purge_expired(date(2026, 12, 3))
        setting = await session.scalar(text("SELECT current_setting('kezin.audit_purge', true)"))
        with pytest.raises(DBAPIError, match="outside the purge job"):
            async with session.begin_nested():
                await session.execute(text("DELETE FROM audit_access_entries"))
        await session.commit()

    assert deleted == 1
    assert setting == "off"
    assert await _ids(maker, AuditAccessEntryModel) == {survivor}
    assert entry not in await _ids(maker, AuditAccessEntryModel)


# --- audits.verify_chain --------------------------------------------------------------------


@_async_test
async def test_an_intact_chain_sends_no_alert(
    integration_settings: Any,
    integration_session_maker: SessionMaker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await _seed_day(integration_session_maker)

    with caplog.at_level(logging.INFO):
        await _run_job(integration_settings, VERIFY_CHAIN_JOB_NAME, TICK)

    assert await _alerts(integration_session_maker) == []
    assert "audit_chain_verified day=2026-12-02" in caplog.text


@_async_test
async def test_a_tampered_entry_triggers_the_alert_once_to_super_admins(
    integration_settings: Any,
    integration_session_maker: SessionMaker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    ids = await _seed_day(integration_session_maker)
    await _privileged(
        integration_session_maker,
        'UPDATE audit_action_entries SET details = \'{"note": "edited"}\'::jsonb WHERE id = :id',
        id=ids[1],
    )

    with caplog.at_level(logging.INFO):
        await _run_job(integration_settings, VERIFY_CHAIN_JOB_NAME, TICK)

    assert await _alerts(integration_session_maker) == [
        ("audit_chain_mismatch", ["super_admin"], "audit_entry", ids[1])
    ]
    errors = [r for r in caplog.records if r.levelno == logging.ERROR and str(ids[1]) in r.message]
    assert len(errors) == 1
    assert "edited" not in caplog.text


@_async_test
async def test_a_deleted_entry_breaks_the_link_and_triggers_the_alert(
    integration_settings: Any,
    integration_session_maker: SessionMaker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    ids = await _seed_day(integration_session_maker)
    await _privileged(
        integration_session_maker, "DELETE FROM audit_action_entries WHERE id = :id", id=ids[1]
    )

    with caplog.at_level(logging.INFO):
        await _run_job(integration_settings, VERIFY_CHAIN_JOB_NAME, TICK)

    assert await _alerts(integration_session_maker) == [
        ("audit_chain_mismatch", ["super_admin"], "audit_entry", ids[2])
    ]


@_async_test
async def test_a_tampered_day_outside_the_window_is_not_checked(
    integration_settings: Any,
    integration_session_maker: SessionMaker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    ids = await _seed_day(integration_session_maker)
    await _privileged(
        integration_session_maker,
        "UPDATE audit_action_entries SET reason = 'x' WHERE id = :id",
        id=ids[1],
    )

    with caplog.at_level(logging.INFO):
        await _run_job(integration_settings, VERIFY_CHAIN_JOB_NAME, TICK + timedelta(days=3))

    assert await _alerts(integration_session_maker) == []
    assert "audit_chain_verified day=2026-12-05" in caplog.text


@_async_test
async def test_the_chain_repository_returns_the_window_in_seq_order_with_its_anchor(
    integration_session_maker: SessionMaker,
) -> None:
    ids = await _seed_day(integration_session_maker)
    end = DAY_START + timedelta(days=1)

    async with integration_session_maker() as session:
        reader = SqlAlchemyAuditChainRepository(session)
        entries = await reader.entries_in_window(DAY_START, end, after_seq=0, limit=10)
        rest = await reader.entries_in_window(DAY_START, end, after_seq=entries[0].seq, limit=1)
        anchor = await reader.entry_before(entries[0].seq)
        nothing = await reader.entry_before(1)

    assert [entry.fields.id for entry in entries] == ids
    assert [entry.fields.id for entry in rest] == [ids[1]]
    assert anchor is not None
    assert anchor.entry_hash == entries[0].prev_hash
    assert nothing is None
    assert entries[0].fields.details == {"note": "ünï"}


class _WritingThenFailingAlerts:
    """A writing port that has already written on the caller's session when it fails."""

    async def send(
        self,
        session: AsyncSession,
        alert_type: str,
        roles: Collection[StaffRole],
        object_type: str | None,
        object_id: UUID | None,
        params: Mapping[str, str],
    ) -> None:
        await _service(TICK).record_access(
            session,
            AuditAccessInput(
                actor=STAFF,
                access_kind="case_view",
                object_type="case",
                object_id=uuid4(),
                reason="complaint",
            ),
        )
        raise RuntimeError("alert store down")


@_async_test
async def test_a_failing_alert_rolls_back_what_it_wrote_on_the_job_session(
    integration_session_maker: SessionMaker,
) -> None:
    maker = integration_session_maker
    ids = await _seed_day(maker)
    await _privileged(
        maker, "UPDATE audit_action_entries SET reason = 'x' WHERE id = :id", id=ids[0]
    )
    job = verify_chain_job(SqlAlchemyAuditChainRepository, _WritingThenFailingAlerts())

    async with maker() as session:
        with pytest.raises(RuntimeError, match="alert store down"):
            await job.handler(session, {"timestamp": int(TICK.timestamp())})
        await session.rollback()

    async with maker() as session:
        count = await session.scalar(select(func.count()).select_from(AuditAccessEntryModel))
    assert count == 0
