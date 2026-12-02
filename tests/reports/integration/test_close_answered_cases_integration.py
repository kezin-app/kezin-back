"""`reports.close_answered_cases` with the real worker (reports.md §7; BRQ-11 S2 step 3, R9, 4.6,
AC5). The case is made and answered through the API and the database, the job runs in the worker
with the composition root's registrations, and the outbox row is read back."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.core.jobs import defer_job_now
from app.core.outbox.models import OutboxEventModel
from app.modules.reports.application.jobs import CLOSE_ANSWERED_CASES_JOB_NAME
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ReportCaseGroupModel,
    ReportCaseModel,
    ReportCaseStatusHistoryModel,
)
from tests.geo.integration.geo_support import new_user
from tests.integration_helpers import run_db_operation
from tests.outbox_harness import OutboxHarness
from tests.reports.integration.reports_support import (
    answer_case,
    seed_case,
    seed_permanent_ban,
)

pytestmark = pytest.mark.integration


def _run_job(settings: Any) -> None:
    async def scenario() -> None:
        async with OutboxHarness(
            settings,
            events=build_event_registry(),
            subscribers=build_subscribers(),
            jobs=build_module_jobs(),
        ) as harness:
            await defer_job_now(
                harness.runtime.job_app, harness.jobs, CLOSE_ANSWERED_CASES_JOB_NAME
            )
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())


def _case(case_id: UUID) -> ReportCaseModel:
    async def read(session: AsyncSession) -> ReportCaseModel:
        return (
            await session.execute(select(ReportCaseModel).where(ReportCaseModel.id == case_id))
        ).scalar_one()

    return run_db_operation(read)


def _answered(
    reporter: UUID, *, window_ended: bool, severity: str | None = "s3", **columns: Any
) -> UUID:
    now = datetime.now(UTC)
    case_id = seed_case(reporter_user_id=reporter, severity=severity, **columns)
    until = now - timedelta(minutes=5) if window_ended else now + timedelta(days=3)
    answer_case(case_id, replied_at=until - timedelta(days=14), appeal_until=until)
    return case_id


def test_an_answered_case_past_its_window_is_closed_once(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    due = _answered(reporter.id, window_ended=True)
    open_window = _answered(reporter.id, window_ended=False, category="r7")

    _run_job(integration_settings)
    _run_job(integration_settings)

    closed = _case(due)
    assert closed.status == "closed" and closed.close_reason == "appeal_window_elapsed"
    assert closed.closed_at is not None and closed.retention_until is not None
    # S3: 12 months from the close.
    assert closed.retention_until.year == closed.closed_at.year + 1
    still_open = _case(open_window)
    assert still_open.status == "answered" and still_open.closed_at is None

    async def read(session: AsyncSession) -> tuple[Any, Any]:
        history = (
            (
                await session.execute(
                    select(ReportCaseStatusHistoryModel.status).where(
                        ReportCaseStatusHistoryModel.case_id == due
                    )
                )
            )
            .scalars()
            .all()
        )
        events = (
            (
                await session.execute(
                    select(OutboxEventModel).where(
                        OutboxEventModel.name == "reports.case.status_changed",
                        OutboxEventModel.aggregate_id == due,
                    )
                )
            )
            .scalars()
            .all()
        )
        return history, events

    history, events = run_db_operation(read)
    assert sorted(history) == ["answered", "closed", "decided", "received"]
    assert len(events) == 1
    payload = events[0].payload
    assert (payload["previous_status"], payload["status"]) == ("answered", "closed")
    assert payload["outcome"] == "action_taken" and payload["notify_subject_user_id"] == str(
        reporter.id
    )
    assert "reply_text" not in payload


def test_high_severity_and_a_permanent_ban_are_kept_for_36_months(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    target = new_user(integration_client, integration_settings)
    severe = _answered(reporter.id, window_ended=True, severity="s1", category="r1")
    banned = _answered(
        reporter.id, window_ended=True, category="r7", target_owner_user_id=target.id
    )
    seed_permanent_ban(banned, target.id)
    no_severity = _answered(reporter.id, window_ended=True, severity=None, category="r16")

    _run_job(integration_settings)

    for case_id, years in ((severe, 3), (banned, 3), (no_severity, 1)):
        case = _case(case_id)
        assert case.status == "closed"
        assert case.closed_at is not None and case.retention_until is not None
        assert case.retention_until.year == case.closed_at.year + years


def test_closing_the_last_open_case_of_a_group_closes_the_group(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    other = new_user(integration_client, integration_settings)
    target = new_user(integration_client, integration_settings)
    group_id = _seed_group(target.id)
    first = _answered(
        reporter.id, window_ended=True, group_id=group_id, target_owner_user_id=target.id
    )
    second = _answered(
        other.id, window_ended=False, group_id=group_id, target_owner_user_id=target.id
    )

    _run_job(integration_settings)
    assert _group(group_id).status == "open"
    run_db_operation(_end_window(second))
    _run_job(integration_settings)

    assert _case(first).status == "closed" and _case(second).status == "closed"
    group = _group(group_id)
    assert group.status == "closed" and group.closed_at is not None


def _seed_group(target_id: UUID) -> UUID:
    from uuid import uuid4

    group_id = uuid4()

    async def insert(session: AsyncSession) -> None:
        session.add(
            ReportCaseGroupModel(
                id=group_id,
                kind="target",
                target_type="user",
                target_id=target_id,
                subject_user_id=target_id,
                status="open",
                nearest_due_at=datetime.now(UTC) + timedelta(days=10),
            )
        )
        await session.commit()

    run_db_operation(insert)
    return group_id


def _group(group_id: UUID) -> ReportCaseGroupModel:
    async def read(session: AsyncSession) -> ReportCaseGroupModel:
        return (
            await session.execute(
                select(ReportCaseGroupModel).where(ReportCaseGroupModel.id == group_id)
            )
        ).scalar_one()

    return run_db_operation(read)


def _end_window(case_id: UUID):
    from sqlalchemy import update

    async def write(session: AsyncSession) -> None:
        await session.execute(
            update(ReportCaseModel)
            .where(ReportCaseModel.id == case_id)
            .values(appeal_until=datetime.now(UTC) - timedelta(minutes=1))
        )
        await session.commit()

    return write
