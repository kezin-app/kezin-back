"""Cases nobody is answered on (`event_review`, `staff_report`): an action is their decision, they
leave the queue, run no further deadlines and close 14 days later (BRQ-13 S1 steps 5-6, 4.6, R1,
R5; reports.md §3)."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.core.jobs import defer_job_now
from app.modules.reports.application.jobs import (
    CLOSE_ANSWERED_CASES_JOB_NAME,
    FLAG_CASE_DEADLINES_JOB_NAME,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ReportCaseModel,
    ReportCaseStatusHistoryModel,
)
from tests.auth.staff_harness import Staff
from tests.integration_helpers import auth_headers, run_db_operation
from tests.outbox_harness import OutboxHarness
from tests.reports.integration.reports_support import seed_case, seed_user

pytestmark = pytest.mark.integration

ACTIONS = "/v1/admin/reports/actions"
QUEUE = "/v1/admin/reports/queue"


def _headers(client: TestClient, staff: Staff) -> dict[str, str]:
    response = staff.sign_in(client)
    assert response.status_code == 200
    return auth_headers(response.json()["access_token"])


def _action(case_id: UUID, action_type: str, target_type: str, target_id: UUID) -> dict[str, Any]:
    restrictive = action_type not in {"approve_event", "restore"}
    return {
        "case_id": str(case_id),
        "action_type": action_type,
        "target_type": target_type,
        "target_id": str(target_id),
        "rule_code": "P7" if restrictive else None,
        "reason": "Insults towards participants after a warning." if restrictive else None,
        "severity": "s3",
        "restriction_kind": None,
        "duration_days": 14 if action_type == "suspend" else None,
        "is_interim": False,
        "is_suspected_minor": False,
        "reverts_action_id": None,
        "automated_decision_id": None,
        "evidence_ref": None,
        "authority_order_ref": None,
        "expected_target_state": None,
        "review_round": None,
    }


def _staff_case(subject: UUID, **columns: Any) -> UUID:
    return seed_case(
        reporter_user_id=uuid4(),
        target_owner_user_id=subject,
        kind="staff_report",
        **columns,
    )


def _case(case_id: UUID) -> ReportCaseModel:
    async def read(session: AsyncSession) -> ReportCaseModel:
        return (
            await session.execute(select(ReportCaseModel).where(ReportCaseModel.id == case_id))
        ).scalar_one()

    return run_db_operation(read)


def _history(case_id: UUID) -> list[str]:
    async def read(session: AsyncSession) -> list[str]:
        model = ReportCaseStatusHistoryModel
        rows = await session.execute(
            select(model.status)
            .where(model.case_id == case_id)
            .order_by(model.occurred_at, model.id)
        )
        return list(rows.scalars())

    return run_db_operation(read)


def _queued(client: TestClient, headers: dict[str, str]) -> set[str | None]:
    response = client.get(QUEUE, params={"limit": 100, "sort_key": "created_at"}, headers=headers)
    assert response.status_code == 200, response.text
    return {item["case_id"] for item in response.json()["items"]}


def _run_job(settings: Any, job: str) -> None:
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


def test_an_interim_action_keeps_the_staff_case_open_and_the_next_action_decides_it(
    integration_client: TestClient,
) -> None:
    subject = seed_user()
    case_id = _staff_case(subject, status="triaged")
    moderator = _headers(integration_client, Staff("moderator"))

    interim = integration_client.post(
        ACTIONS,
        json=_action(case_id, "suspend", "user", subject) | {"is_interim": True},
        headers=moderator,
    )
    assert interim.status_code == 201, interim.text
    assert _case(case_id).status == "triaged"
    assert str(case_id) in _queued(integration_client, moderator)

    warned = integration_client.post(
        ACTIONS, json=_action(case_id, "warn", "user", subject), headers=moderator
    )

    assert warned.status_code == 201, warned.text
    stored = _case(case_id)
    assert stored.status == "decided" and stored.decided_at is not None
    assert _history(case_id)[-1] == "decided"
    assert str(case_id) not in _queued(integration_client, moderator)
    # Still open for a later action, such as lifting what was just applied.
    restored = integration_client.post(
        ACTIONS,
        json=_action(case_id, "restore", "user", subject)
        | {
            "reverts_action_id": interim.json()["moderation_action_id"],
            "restore_reason": "moderator_lifted",
        },
        headers=moderator,
    )
    assert restored.status_code == 201, restored.text


def test_an_approved_review_is_decided_and_does_not_count_towards_repetition(
    integration_client: TestClient,
) -> None:
    organizer = seed_user()
    event_id = uuid4()
    review = seed_case(
        reporter_user_id=None,  # type: ignore[arg-type]
        target_owner_user_id=organizer,
        kind="event_review",
        source="system",
        target_type="event",
        target_id=event_id,
        category=None,
        description=None,
        review_round=1,
    )
    other = seed_case(reporter_user_id=seed_user(), target_owner_user_id=organizer)
    moderator = _headers(integration_client, Staff("moderator"))

    approved = integration_client.post(
        ACTIONS,
        json=_action(review, "approve_event", "event", event_id)
        | {"review_round": 1, "expected_target_state": "under_review"},
        headers=moderator,
    )

    assert approved.status_code == 201, approved.text
    assert _case(review).status == "decided"
    assert str(review) not in _queued(integration_client, moderator)
    case = integration_client.get(f"/v1/admin/reports/cases/{other}", headers=moderator)
    assert case.status_code == 200, case.text
    assert case.json()["severity_guidance"]["same_level_actions_last_12_months"] == 0


def test_a_decided_case_is_never_overdue_and_closes_after_the_appeal_window(
    integration_settings: Any, integration_stores: None
) -> None:
    now = datetime.now(UTC)
    subject = seed_user()
    old = now - timedelta(days=30)
    closable = _staff_case(
        subject, status="decided", created_at=old, decided_at=now - timedelta(days=15)
    )
    recent = _staff_case(
        subject, status="decided", created_at=old, decided_at=now - timedelta(days=13)
    )
    report = seed_case(
        reporter_user_id=uuid4(),
        status="decided",
        created_at=old,
        decided_at=now - timedelta(days=15),
    )

    _run_job(integration_settings, FLAG_CASE_DEADLINES_JOB_NAME)
    _run_job(integration_settings, CLOSE_ANSWERED_CASES_JOB_NAME)

    assert _case(closable).overdue_at is None and _case(recent).overdue_at is None
    assert (_case(closable).status, _case(closable).close_reason) == (
        "closed",
        "appeal_window_elapsed",
    )
    assert _case(recent).status == "decided"
    # A report still awaits its reply.
    assert _case(report).status == "decided" and _case(report).overdue_at is not None
