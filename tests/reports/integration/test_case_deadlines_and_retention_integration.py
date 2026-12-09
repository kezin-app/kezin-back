"""`reports.flag_case_deadlines` and `reports.purge_retained_cases` with the real worker
(reports story 10-14; BRQ-13 A2, A9, AC3; BRQ-11 R9; NFR-11)."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.core.jobs import defer_job_now
from app.core.outbox.models import OutboxEventModel
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationStaffAlertModel,
)
from app.modules.reports.application.jobs import (
    FLAG_CASE_DEADLINES_JOB_NAME,
    PURGE_RETAINED_CASES_JOB_NAME,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ModerationActionModel,
    ReportCaseEvidenceModel,
    ReportCaseModel,
    ReportCasePoliceReportModel,
    ReportCaseStatusHistoryModel,
    ReportTargetSnapshotModel,
)
from tests.integration_helpers import run_db_operation
from tests.outbox_harness import OutboxHarness
from tests.reports.integration.reports_support import seed_case, seed_permanent_ban

pytestmark = pytest.mark.integration


def _run(settings: Any, job: str) -> None:
    async def scenario() -> None:
        async with OutboxHarness(
            settings,
            events=build_event_registry(),
            subscribers=build_subscribers(),
            jobs=build_module_jobs(),
        ) as harness:
            await defer_job_now(harness.runtime.job_app, harness.jobs, job)
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())


def _case(case_id: UUID) -> ReportCaseModel | None:
    async def read(session: AsyncSession) -> ReportCaseModel | None:
        return (
            await session.execute(select(ReportCaseModel).where(ReportCaseModel.id == case_id))
        ).scalar_one_or_none()

    return run_db_operation(read)


def _staff_alerts() -> list[NotificationStaffAlertModel]:
    async def read(session: AsyncSession) -> list[NotificationStaffAlertModel]:
        return list((await session.execute(select(NotificationStaffAlertModel))).scalars())

    return run_db_operation(read)


def test_a_case_gets_its_80_percent_mark_and_later_its_overdue_mark_once(
    integration_settings: Any,
    integration_stores: None,
) -> None:
    # The job flags every case and the alert check reads every staff alert, so the tables must
    # not hold the cases and alerts an earlier test left behind.
    now = datetime.now(UTC)
    reporter = uuid4()
    early = seed_case(
        reporter_user_id=reporter,
        created_at=now - timedelta(days=2),
        received_at=now - timedelta(days=2),
    )
    near = seed_case(
        reporter_user_id=reporter,
        category="r7",
        created_at=now - timedelta(days=17),
        received_at=now - timedelta(days=17),
        due_at=now + timedelta(days=3),
    )
    late = seed_case(
        reporter_user_id=reporter,
        category="r8",
        created_at=now - timedelta(days=21),
        received_at=now - timedelta(days=21),
        due_at=now - timedelta(days=1),
    )

    _run(integration_settings, FLAG_CASE_DEADLINES_JOB_NAME)
    first = {case_id: _case(case_id) for case_id in (early, near, late)}
    _run(integration_settings, FLAG_CASE_DEADLINES_JOB_NAME)

    assert first[early].deadline_alerted_at is None and first[early].overdue_at is None
    assert first[near].deadline_alerted_at is not None and first[near].overdue_at is None
    assert first[late].deadline_alerted_at is not None and first[late].overdue_at is not None
    again = _case(late)
    assert again.overdue_at == first[late].overdue_at

    # Staff alerts through notifications `StaffAlertService` (story 20-12): one per case, with
    # the case number, and the deadline on the 80 % alert only.
    alerts = {alert.object_id: alert for alert in _staff_alerts()}
    assert set(alerts) == {near, late}
    near_case, late_case = _case(near), _case(late)
    assert (alerts[near].alert_type, alerts[near].object_type) == ("case_deadline_80", "case")
    assert alerts[near].params == {
        "case_number": near_case.case_number,
        "due_at": near_case.due_at.astimezone(UTC).isoformat(),
    }
    assert (alerts[late].alert_type, alerts[late].object_type) == ("case_overdue", "case")
    assert alerts[late].params == {"case_number": late_case.case_number}
    assert all(alert.email_sent_at is None for alert in alerts.values())  # no staff account


def _retained(now: datetime, **columns: Any) -> UUID:
    return seed_case(
        reporter_user_id=uuid4(),
        status="closed",
        closed_at=now - timedelta(days=400),
        close_reason="appeal_window_elapsed",
        retention_until=now - timedelta(days=1),
        **columns,
    )


def test_expired_closed_cases_are_deleted_with_their_rows_and_open_or_held_ones_stay(
    integration_settings: Any,
) -> None:
    now = datetime.now(UTC)
    media_id = uuid4()
    snapshot_id = uuid4()

    async def seed_snapshot(session: AsyncSession) -> None:
        session.add(
            ReportTargetSnapshotModel(
                id=snapshot_id,
                target_type="avatar",
                target_id=media_id,
                owner_user_id=None,
                title="Photo",
                payload={},
                media_ids=[media_id],
                captured_at=now,
            )
        )
        await session.commit()

    run_db_operation(seed_snapshot)
    purged = _retained(
        now, snapshot_id=snapshot_id, target_type="avatar", target_id=media_id, category="r3"
    )
    evidence = uuid4()

    async def seed_rows(session: AsyncSession) -> None:
        session.add(ReportCaseEvidenceModel(case_id=purged, media_id=evidence, position=1))
        await session.commit()

    run_db_operation(seed_rows)
    ban = seed_permanent_ban(purged, uuid4())
    still_retained = seed_case(
        reporter_user_id=uuid4(),
        status="closed",
        closed_at=now,
        close_reason="appeal_window_elapsed",
        retention_until=now + timedelta(days=100),
        category="r7",
    )
    held = _retained(now, category="r8")

    async def seed_police(session: AsyncSession) -> None:
        session.add(
            ReportCasePoliceReportModel(
                id=uuid4(),
                case_id=held,
                police_report_ref="KUI-7",
                reported_at=now,
                recorded_by=uuid4(),
            )
        )
        await session.commit()

    run_db_operation(seed_police)
    open_case = seed_case(reporter_user_id=uuid4(), category="r9")

    _run(integration_settings, PURGE_RETAINED_CASES_JOB_NAME)
    _run(integration_settings, PURGE_RETAINED_CASES_JOB_NAME)

    assert _case(purged) is None
    for kept in (still_retained, held, open_case):
        assert _case(kept) is not None

    async def read(session: AsyncSession) -> tuple[Any, ...]:
        history = await session.scalar(
            select(func.count())
            .select_from(ReportCaseStatusHistoryModel)
            .where(ReportCaseStatusHistoryModel.case_id == purged)
        )
        snapshots = await session.scalar(
            select(func.count())
            .select_from(ReportTargetSnapshotModel)
            .where(ReportTargetSnapshotModel.id == snapshot_id)
        )
        action = (
            await session.execute(
                select(ModerationActionModel).where(ModerationActionModel.id == ban)
            )
        ).scalar_one()
        events = (
            (
                await session.execute(
                    select(OutboxEventModel).where(OutboxEventModel.name == "reports.case.purged")
                )
            )
            .scalars()
            .all()
        )
        return history, snapshots, action, events

    history, snapshots, action, events = run_db_operation(read)
    assert history == 0 and snapshots == 0
    assert action.case_id is None
    mine = [e for e in events if str(purged) in e.payload["case_ids"]]
    assert len(mine) == 1
    assert set(mine[0].payload["media_ids"]) == {str(media_id), str(evidence)}
