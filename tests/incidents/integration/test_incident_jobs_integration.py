"""`incidents.flag_deadlines` and `incidents.erase_notice_recipients` on PostgreSQL (story 23-7;
incidents.md §2.3, §7; BRQ-13 A14, NFR-11; D-27; SPEC CAP-8, DEC-I1, DEC-I7).

The repositories run against the real tables and triggers; the jobs run in the real worker with
the clock advanced through their `clock` parameter. Job-run counts are never asserted: the jobs
are queued by hand and their effects checked."""

import asyncio
import functools
from collections.abc import Callable, Collection, Coroutine, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.clock import Clock
from app.common.contracts.accounts import StaffRole
from app.common.events.jobs import JobDefinition
from app.core.dependencies import build_event_registry
from app.core.jobs import defer_job_now
from app.modules.incidents.application.jobs import (
    erase_notice_recipients_job,
    flag_deadlines_job,
)
from app.modules.incidents.application.use_cases.flag_incident_deadlines import (
    FlagIncidentDeadlinesUseCase,
)
from app.modules.incidents.infrastructure.persistence.sqlalchemy_deadline_repository import (
    SqlAlchemyIncidentDeadlineRepository,
)
from app.modules.incidents.infrastructure.persistence.sqlalchemy_models import (
    IncidentModel,
    IncidentUserNoticeModel,
)
from app.modules.incidents.infrastructure.persistence.sqlalchemy_notice_recipient_repository import (
    SqlAlchemyNoticeRecipientRepository,
)
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
DISCOVERED = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
AUTHORITY_DUE = DISCOVERED + timedelta(days=1)
POINT_75 = DISCOVERED + timedelta(hours=18)
TEXTS = {"ru": "Уведомление", "kk": "Хабарлама", "en": "Notice"}
_numbers = iter(range(1, 1000))


def _incident(**columns: Any) -> IncidentModel:
    values: dict[str, Any] = {
        "id": uuid4(),
        "incident_number": f"INC-2026-{next(_numbers):03d}",
        "title": "Leaked export",
        "description": "An export file was reachable without a session.",
        "discovered_at": DISCOVERED,
        "registered_at": DISCOVERED + timedelta(minutes=30),
        "registered_by": uuid4(),
        "responsible_person": "Responsible Person",
        "systems": ["backend"],
        "authority_due_at": AUTHORITY_DUE,
    }
    values.update(columns)
    return IncidentModel(**values)


def _closed(closed_at: datetime, **columns: Any) -> IncidentModel:
    return _incident(
        status="closed",
        classification="personal_data_breach",
        authority_notified_at=DISCOVERED + timedelta(hours=2),
        users_notified_at=DISCOVERED + timedelta(hours=3),
        root_cause="Missing check",
        fix="Check added",
        closed_at=closed_at,
        closed_by=uuid4(),
        **columns,
    )


def _notice(incident_id: UUID, user_ids: list[UUID]) -> IncidentUserNoticeModel:
    return IncidentUserNoticeModel(
        id=uuid4(),
        incident_id=incident_id,
        audience="listed_users",
        user_ids=user_ids,
        recipients_count=len(user_ids),
        channels=["in_app", "push"],
        texts=TEXTS,
        sent_at=DISCOVERED + timedelta(hours=3),
        sent_by=uuid4(),
    )


async def _insert(session_maker: SessionMaker, *rows: Any) -> None:
    async with session_maker() as session:
        for row in rows:
            session.add(row)
            await session.flush()
        await session.commit()


async def _incident_row(session_maker: SessionMaker, incident_id: UUID) -> IncidentModel:
    async with session_maker() as session:
        return (
            await session.execute(select(IncidentModel).where(IncidentModel.id == incident_id))
        ).scalar_one()


async def _notice_row(session_maker: SessionMaker, notice_id: UUID) -> IncidentUserNoticeModel:
    async with session_maker() as session:
        return (
            await session.execute(
                select(IncidentUserNoticeModel).where(IncidentUserNoticeModel.id == notice_id)
            )
        ).scalar_one()


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


class RecordingAlerts:
    """Stands in for `StaffAlertService`; records what the worker sent."""

    def __init__(self, *, fail: bool = False) -> None:
        self.sent: list[tuple[str, UUID | None, dict[str, str]]] = []
        self.fail = fail

    async def send(
        self,
        session: AsyncSession,
        alert_type: str,
        roles: Collection[StaffRole],
        object_type: str | None,
        object_id: UUID | None,
        params: Mapping[str, str],
    ) -> None:
        if self.fail:
            raise RuntimeError("alert store unavailable")
        assert tuple(roles) == ("super_admin", "admin") and object_type == "incident"
        self.sent.append((alert_type, object_id, dict(params)))


def _without_schedule(job: JobDefinition) -> JobDefinition:
    """Only the runs queued by the test happen: no cron tick uses the real time."""
    return replace(job, cron=None)


async def _run_jobs(settings: Any, job: JobDefinition) -> None:
    async with OutboxHarness(
        settings, events=build_event_registry(), jobs=(_without_schedule(job),)
    ) as harness:
        await defer_job_now(harness.runtime.job_app, harness.jobs, job.name)
        await harness.run_until_idle()
        assert await harness.count("outbox_dead_letters") == 0


async def _flag_at(settings: Any, alerts: RecordingAlerts, at: datetime) -> None:
    clock: Clock = lambda: at  # noqa: E731
    await _run_jobs(
        settings,
        flag_deadlines_job(
            deadlines_for=SqlAlchemyIncidentDeadlineRepository, alerts=alerts, clock=clock
        ),
    )


@_async_test
async def test_the_worker_flags_75_percent_then_overdue_once_each(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    counting = _incident()
    await _insert(integration_session_maker, counting)
    alerts = RecordingAlerts()

    await _flag_at(integration_settings, alerts, POINT_75 - timedelta(minutes=1))
    before = await _incident_row(integration_session_maker, counting.id)
    await _flag_at(integration_settings, alerts, POINT_75)
    await _flag_at(integration_settings, alerts, POINT_75 + timedelta(minutes=15))
    at_75 = await _incident_row(integration_session_maker, counting.id)
    await _flag_at(integration_settings, alerts, AUTHORITY_DUE)
    await _flag_at(integration_settings, alerts, AUTHORITY_DUE + timedelta(minutes=15))
    overdue = await _incident_row(integration_session_maker, counting.id)

    assert before.alerted_75_at is None and before.overdue_alerted_at is None
    assert at_75.alerted_75_at == POINT_75 and at_75.overdue_alerted_at is None
    assert overdue.alerted_75_at == POINT_75 and overdue.overdue_alerted_at == AUTHORITY_DUE
    params = {"incident_number": counting.incident_number}
    assert alerts.sent == [
        ("incident_deadline_75", counting.id, {**params, "due_at": AUTHORITY_DUE.isoformat()}),
        ("incident_overdue", counting.id, params),
    ]
    assert overdue.status == "open"


@_async_test
async def test_the_worker_skips_closed_notified_and_not_a_breach_incidents(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    closed = _closed(DISCOVERED + timedelta(hours=5))
    notified = _incident(status="contained", authority_notified_at=DISCOVERED + timedelta(hours=1))
    not_a_breach = _incident(classification="not_personal_data_breach")
    late = _incident()
    await _insert(integration_session_maker, closed, notified, not_a_breach, late)
    alerts = RecordingAlerts()

    await _flag_at(integration_settings, alerts, AUTHORITY_DUE + timedelta(days=2))

    assert alerts.sent == [
        ("incident_overdue", late.id, {"incident_number": late.incident_number}),
    ]
    for skipped in (closed, notified, not_a_breach):
        row = await _incident_row(integration_session_maker, skipped.id)
        assert row.alerted_75_at is None and row.overdue_alerted_at is None
    flagged = await _incident_row(integration_session_maker, late.id)
    assert flagged.alerted_75_at == flagged.overdue_alerted_at == AUTHORITY_DUE + timedelta(days=2)


@_async_test
async def test_a_failing_alert_rolls_the_flag_back(integration_session_maker: SessionMaker) -> None:
    counting = _incident()
    await _insert(integration_session_maker, counting)

    async with integration_session_maker() as session:
        use_case = FlagIncidentDeadlinesUseCase(
            SqlAlchemyIncidentDeadlineRepository(session),
            RecordingAlerts(fail=True),
            session,
            clock=lambda: POINT_75,
        )
        with pytest.raises(RuntimeError):
            await use_case.execute()
        await session.rollback()

    row = await _incident_row(integration_session_maker, counting.id)
    assert row.alerted_75_at is None


@_async_test
async def test_candidates_are_the_counting_incidents_with_a_due_unset_flag(
    integration_session_maker: SessionMaker,
) -> None:
    early = _incident()
    at_75 = _incident()
    flagged_75 = _incident(alerted_75_at=POINT_75)
    flagged_both = _incident(alerted_75_at=POINT_75, overdue_alerted_at=AUTHORITY_DUE)
    other_deadline = _incident(
        discovered_at=DISCOVERED - timedelta(days=1),
        registered_at=DISCOVERED - timedelta(days=1),
        authority_due_at=DISCOVERED,
    )
    closed = _closed(DISCOVERED + timedelta(hours=5))
    await _insert(
        integration_session_maker, early, at_75, flagged_75, flagged_both, other_deadline, closed
    )

    async def candidates(now: datetime, limit: int = 10) -> list[UUID]:
        async with integration_session_maker() as session:
            found = await SqlAlchemyIncidentDeadlineRepository(session).list_deadline_candidates(
                now, limit
            )
            return [candidate.id for candidate in found]

    # One minute before the 75 % point of the DISCOVERED incidents: only the earlier incident,
    # whose deadline has passed.
    assert await candidates(POINT_75 - timedelta(minutes=1)) == [other_deadline.id]
    at_point = set(await candidates(POINT_75))
    assert at_point == {other_deadline.id, early.id, at_75.id}
    at_deadline = await candidates(AUTHORITY_DUE)
    assert at_deadline[0] == other_deadline.id
    assert set(at_deadline) == {other_deadline.id, early.id, at_75.id, flagged_75.id}
    assert await candidates(AUTHORITY_DUE, limit=1) == [other_deadline.id]


@_async_test
async def test_a_mark_matches_nothing_once_the_incident_no_longer_counts(
    integration_session_maker: SessionMaker,
) -> None:
    counting = _incident()
    closed = _closed(DISCOVERED + timedelta(hours=5))
    notified = _incident(status="contained", authority_notified_at=DISCOVERED)
    not_a_breach = _incident(classification="not_personal_data_breach")
    flagged = _incident(alerted_75_at=POINT_75)
    await _insert(integration_session_maker, counting, closed, notified, not_a_breach, flagged)

    async def mark(incident_id: UUID, **flags: datetime | None) -> bool:
        async with integration_session_maker() as session:
            values = {"alerted_75_at": None, "overdue_alerted_at": None, **flags}
            marked = await SqlAlchemyIncidentDeadlineRepository(session).mark_deadline(
                incident_id, **values
            )
            await session.commit()
            return marked

    assert await mark(counting.id, alerted_75_at=POINT_75)
    assert not await mark(counting.id, alerted_75_at=AUTHORITY_DUE)
    for skipped in (closed.id, notified.id, not_a_breach.id):
        assert not await mark(skipped, alerted_75_at=POINT_75)
    # Both flags at once need both unset: a half-flagged incident takes the overdue mark alone.
    assert not await mark(flagged.id, alerted_75_at=AUTHORITY_DUE, overdue_alerted_at=AUTHORITY_DUE)
    assert await mark(flagged.id, overdue_alerted_at=AUTHORITY_DUE)
    assert not await mark(flagged.id)
    row = await _incident_row(integration_session_maker, counting.id)
    assert row.alerted_75_at == POINT_75


@_async_test
async def test_the_worker_erases_recipients_of_incidents_closed_over_12_months_ago(
    integration_settings: Any, integration_session_maker: SessionMaker
) -> None:
    now = datetime(2027, 12, 10, 22, 45, tzinfo=UTC)
    old = _closed(datetime(2026, 12, 10, 22, 0, tzinfo=UTC))
    recent = _closed(datetime(2026, 12, 10, 23, 0, tzinfo=UTC))
    still_open = _incident(status="users_notified", users_notified_at=DISCOVERED)
    old_notices = [_notice(old.id, [uuid4(), uuid4()]), _notice(old.id, [uuid4()])]
    recent_notice = _notice(recent.id, [uuid4()])
    open_notice = _notice(still_open.id, [uuid4(), uuid4(), uuid4()])
    await _insert(
        integration_session_maker, old, recent, still_open, *old_notices, recent_notice, open_notice
    )
    clock: Clock = lambda: now  # noqa: E731
    job = erase_notice_recipients_job(notices_for=SqlAlchemyNoticeRecipientRepository, clock=clock)

    await _run_jobs(integration_settings, job)
    await _run_jobs(integration_settings, job)

    for notice, count in zip(old_notices, (2, 1), strict=True):
        row = await _notice_row(integration_session_maker, notice.id)
        assert row.user_ids == [] and row.recipients_count == count
        assert row.texts == TEXTS and row.channels == ["in_app", "push"]
    for kept in (recent_notice, open_notice):
        row = await _notice_row(integration_session_maker, kept.id)
        assert row.user_ids == kept.user_ids


@_async_test
async def test_the_erasure_works_in_batches(integration_session_maker: SessionMaker) -> None:
    old = _closed(datetime(2025, 1, 1, tzinfo=UTC))
    notices = [_notice(old.id, [uuid4()]) for _ in range(3)]
    await _insert(integration_session_maker, old, *notices)

    async def erase(limit: int) -> int:
        async with integration_session_maker() as session:
            erased = await SqlAlchemyNoticeRecipientRepository(session).erase_recipients(
                datetime(2026, 1, 1, tzinfo=UTC), limit
            )
            await session.commit()
            return erased

    assert [await erase(2) for _ in range(3)] == [2, 1, 0]
