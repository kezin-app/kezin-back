"""`reports_create_appeal` through the real app and database (reports.yaml; BRQ-11 S2 step 3,
S4, R3, AC5, AC9). One scenario per subject type: the SQL and the unique indexes are the risk."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reports.infrastructure.persistence.sqlalchemy_models import ReportCaseModel
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import run_db_operation
from tests.reports.integration.reports_support import (
    answer_case,
    record_reliability_decision,
    seed_case,
)

pytestmark = pytest.mark.integration


def _appeal(client: TestClient, user: Any, subject_type: str, subject_id: UUID) -> Any:
    return client.post(
        "/v1/appeals",
        json={
            "subject_type": subject_type,
            "subject_id": str(subject_id),
            "description": None,
            "evidence_media_ids": [],
        },
        headers={**headers_for(user), "Idempotency-Key": str(uuid4())},
    )


def _case(case_id: UUID) -> ReportCaseModel:
    async def read(session: AsyncSession) -> ReportCaseModel:
        return (
            await session.execute(select(ReportCaseModel).where(ReportCaseModel.id == case_id))
        ).scalar_one()

    return run_db_operation(read)


def test_appealing_a_reply_opens_an_r15_case_and_marks_the_original_appealed(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = new_user(integration_client, integration_settings)
    original = seed_case(reporter_user_id=user.id)
    now = datetime.now(UTC)
    answer_case(original, replied_at=now - timedelta(days=1), appeal_until=now + timedelta(days=13))

    response = _appeal(integration_client, user, "case_reply", original)

    assert response.status_code == 201, response.text
    body = response.json()
    assert_matches_contract_schema(body, "ReportCaseCreatedResponse")
    appeal = _case(UUID(body["case_id"]))
    assert (appeal.kind, appeal.category, appeal.target_type) == ("appeal", "r15", "platform")
    assert appeal.appeal_of_case_id == original and appeal.appeal_subject_type == "case_reply"
    assert appeal.due_at - appeal.created_at == timedelta(days=20)
    assert _case(original).status == "appealed"
    assert_error_response(
        _appeal(integration_client, user, "case_reply", original),
        status=409,
        error_code="REPORT_APPEAL_ALREADY_FILED",
    )


def test_appealing_an_automated_decision_sets_the_three_working_day_review(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = new_user(integration_client, integration_settings)
    decision_id = record_reliability_decision(user.id)

    response = _appeal(integration_client, user, "automated_decision", decision_id)

    assert response.status_code == 201, response.text
    appeal = _case(UUID(response.json()["case_id"]))
    assert appeal.appeal_of_automated_decision_id == decision_id
    assert appeal.review_due_at is not None and appeal.review_due_at > appeal.created_at
    assert appeal.review_due_at - appeal.created_at >= timedelta(days=3)
    # The target is two working days, before the three of the legal maximum (BRQ-13 R1).
    assert appeal.target_due_at is not None
    assert appeal.created_at + timedelta(days=2) <= appeal.target_due_at < appeal.review_due_at


def test_another_users_subject_is_not_found_and_an_unanswered_case_is_not_allowed(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = new_user(integration_client, integration_settings)
    stranger = new_user(integration_client, integration_settings)
    own = seed_case(reporter_user_id=user.id)

    assert_error_response(
        _appeal(integration_client, stranger, "case_reply", own),
        status=404,
        error_code="REPORT_APPEAL_SUBJECT_NOT_FOUND",
    )
    assert_error_response(
        _appeal(integration_client, user, "case_reply", own),
        status=409,
        error_code="REPORT_APPEAL_NOT_ALLOWED",
    )
