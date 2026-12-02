"""`AutomatedDecisionService`, `AutomatedDecisionReader` and `reports.expire_automated_decisions`
against the database and the real worker (reports story 10-8; BRQ-11 S4, R7, A10, AC8, AC9;
BRQ-02 S3, R5)."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.automated_decisions import AutomatedDecisionNotActive
from app.core.dependencies import (
    build_event_registry,
    build_module_jobs,
    build_subscribers,
    get_automated_decision_reader,
    get_automated_decision_service,
)
from app.core.jobs import defer_job_now
from app.core.outbox.models import OutboxEventModel
from app.modules.reports.application.jobs import EXPIRE_AUTOMATED_DECISIONS_JOB_NAME
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    AutomatedDecisionModel,
    ReportCaseModel,
)
from tests.integration_helpers import run_db_operation, seed_active_user
from tests.outbox_harness import OutboxHarness
from tests.reports.integration.reports_support import (
    record_reliability_decision,
    seed_case,
    seed_decision,
)

pytestmark = pytest.mark.integration


def _decision(decision_id: UUID) -> AutomatedDecisionModel:
    async def read(session: AsyncSession) -> AutomatedDecisionModel:
        return (
            await session.execute(
                select(AutomatedDecisionModel).where(AutomatedDecisionModel.id == decision_id)
            )
        ).scalar_one()

    return run_db_operation(read)


def _events(decision_id: UUID) -> list[OutboxEventModel]:
    async def read(session: AsyncSession) -> list[OutboxEventModel]:
        rows = await session.execute(
            select(OutboxEventModel)
            .where(OutboxEventModel.aggregate_id == decision_id)
            .order_by(OutboxEventModel.aggregate_seq)
        )
        return list(rows.scalars())

    return run_db_operation(read)


def _case(case_id: UUID) -> ReportCaseModel:
    async def read(session: AsyncSession) -> ReportCaseModel:
        return (
            await session.execute(select(ReportCaseModel).where(ReportCaseModel.id == case_id))
        ).scalar_one()

    return run_db_operation(read)


def test_record_applied_stores_one_row_and_one_event_and_a_second_call_returns_the_first(
    integration_session_maker: Any,
) -> None:
    user_id = asyncio.run(seed_active_user(integration_session_maker))
    first = record_reliability_decision(user_id)
    second = record_reliability_decision(user_id, metric_value=30)

    assert second == first
    row = _decision(first)
    assert (row.decision_type, row.source_module, row.status) == (
        "approval_only_joining",
        "participations",
        "applied",
    )
    assert (row.metric_value, row.threshold, row.unit, row.ends_at) == (40, 50, "percent", None)
    (event,) = _events(first)
    assert event.name == "reports.automated_decision.applied"
    assert event.payload["user_id"] == str(user_id) and event.payload["metric_value"] == 40


def test_a_recovered_metric_lifts_the_decision_resolves_the_appeal_and_a_second_call_is_ignored(
    integration_session_maker: Any,
) -> None:
    user_id = asyncio.run(seed_active_user(integration_session_maker))
    decision_id = record_reliability_decision(user_id)
    appeal = seed_case(
        reporter_user_id=user_id,
        kind="appeal",
        category="r15",
        severity=None,
        appeal_subject_type="automated_decision",
        appeal_of_automated_decision_id=decision_id,
    )
    service = get_automated_decision_service()

    async def recover(session: AsyncSession) -> None:
        await service.report_metric_recovered(session, decision_id, 60, datetime.now(UTC))
        await session.commit()

    async def recover_again(session: AsyncSession) -> None:
        with pytest.raises(AutomatedDecisionNotActive):
            await service.report_metric_recovered(session, decision_id, 70, datetime.now(UTC))

    run_db_operation(recover)
    run_db_operation(recover_again)

    row = _decision(decision_id)
    assert (row.status, row.lift_reason) == ("lifted", "metric_recovered")
    assert row.lifted_at is not None
    closed = _case(appeal)
    assert (closed.status, closed.appeal_outcome, closed.close_reason) == (
        "closed",
        "resolved",
        "resolved_automatically",
    )
    assert [e.name for e in _events(decision_id)] == [
        "reports.automated_decision.applied",
        "reports.automated_decision.lifted",
    ]
    lifted = _events(decision_id)[1]
    assert lifted.payload["lift_reason"] == "metric_recovered"
    status_changes = [e for e in _events(appeal) if e.name == "reports.case.status_changed"]
    assert len(status_changes) == 1 and status_changes[0].payload["appeal_outcome"] == "resolved"


def test_the_reader_returns_the_active_decision_in_the_requested_language(
    integration_session_maker: Any,
) -> None:
    user_id = asyncio.run(seed_active_user(integration_session_maker))
    decision_id = record_reliability_decision(user_id)

    async def read(session: AsyncSession) -> tuple[Any, Any, Any]:
        reader = get_automated_decision_reader(session)
        english = await reader.get_active_decision(user_id, "approval_only_joining", "en")
        russian = await reader.get_active_decision(user_id, "approval_only_joining", "ru")
        other = await reader.get_active_decision(user_id, "invitation_cooldown", "en")
        return english, russian, other

    english, russian, other = run_db_operation(read)

    assert other is None
    assert english.decision_id == decision_id and english.appeal_status == "none"
    assert english.appeal_case_id is None
    assert "40 % < 50 %" in english.reason_text and "approval" in english.reason_text
    assert "подтверждением" in russian.reason_text


def test_the_reader_reports_an_open_appeal_and_nothing_once_lifted(
    integration_session_maker: Any,
) -> None:
    user_id = asyncio.run(seed_active_user(integration_session_maker))
    decision_id = record_reliability_decision(user_id)
    appeal = seed_case(
        reporter_user_id=user_id,
        kind="appeal",
        category="r15",
        severity=None,
        appeal_subject_type="automated_decision",
        appeal_of_automated_decision_id=decision_id,
    )

    async def read(session: AsyncSession) -> Any:
        return await get_automated_decision_reader(session).get_active_decision(
            user_id, "approval_only_joining", "en"
        )

    info = run_db_operation(read)
    assert (info.appeal_status, info.appeal_case_id) == ("open", appeal)

    service = get_automated_decision_service()

    async def recover(session: AsyncSession) -> None:
        await service.report_metric_recovered(session, decision_id, 60, datetime.now(UTC))
        await session.commit()

    run_db_operation(recover)
    assert run_db_operation(read) is None


def test_the_expiry_job_lifts_an_ended_cooldown_once_and_leaves_the_others(
    integration_settings: Any, integration_session_maker: Any
) -> None:
    async def scenario() -> tuple[UUID, UUID]:
        ended_user = await seed_active_user(integration_session_maker)
        running_user = await seed_active_user(integration_session_maker)
        past = datetime.now(UTC) - timedelta(minutes=1)
        ended = await asyncio.to_thread(
            seed_decision, ended_user, applied_at=past - timedelta(days=30), ends_at=past
        )
        running = await asyncio.to_thread(
            seed_decision, running_user, ends_at=datetime.now(UTC) + timedelta(days=5)
        )
        for _ in range(2):
            async with OutboxHarness(
                integration_settings,
                events=build_event_registry(),
                subscribers=build_subscribers(),
                jobs=build_module_jobs(),
            ) as harness:
                await defer_job_now(
                    harness.runtime.job_app, harness.jobs, EXPIRE_AUTOMATED_DECISIONS_JOB_NAME
                )
                await harness.run_until_idle()
                assert await harness.count("outbox_dead_letters") == 0
        return ended, running

    ended, running = asyncio.run(scenario())

    row = _decision(ended)
    assert (row.status, row.lift_reason) == ("lifted", "expired") and row.lifted_at is not None
    (lifted,) = _events(ended)
    assert lifted.name == "reports.automated_decision.lifted"
    assert lifted.payload["lift_reason"] == "expired"
    assert _decision(running).status == "applied" and _events(running) == []
