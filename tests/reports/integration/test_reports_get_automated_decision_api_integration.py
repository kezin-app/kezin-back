"""`reports_get_automated_decision` through the real app, database and auth (reports.yaml;
BRQ-11 S4 step 1, R7, A10, AC8; BRQ-02 S3, R5; BRQ-07 A6)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.modules.users.domain.enums import UserStatus
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import create_authenticated_user
from tests.reports.integration.reports_support import (
    record_reliability_decision,
    seed_case,
    seed_decision,
)

pytestmark = pytest.mark.integration


def _get(client: TestClient, user: Any, decision_id: UUID | str, language: str = "en") -> Any:
    return client.get(
        f"/v1/reports/automated-decisions/{decision_id}", headers=headers_for(user, language)
    )


def test_the_affected_user_reads_the_reliability_notice(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = new_user(integration_client, integration_settings)
    decision_id = record_reliability_decision(user.id)

    response = _get(integration_client, user, decision_id)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "ReportAutomatedDecisionResponse")
    assert body["decision_type"] == "approval_only_joining"
    assert body["title"] == "Approval-only joining"
    assert body["metric"] == {
        "label": "Attendance over the last 10 confirmed events",
        "value": 40,
        "threshold": 50,
        "unit": "percent",
        "comparison_text": "40 % < 50 %",
    }
    assert body["how_to_lift"].startswith("Lifted when attendance reaches 50 %")
    assert (body["status"], body["can_appeal"], body["ends_at"]) == ("applied", True, None)
    assert body["subject"] is None and body["lifted_at"] is None and body["lift_reason"] is None
    assert body["appeal_case_id"] is None and body["appeal_status"] is None


def test_the_cooldown_notice_is_localized_and_names_its_end(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = new_user(integration_client, integration_settings)
    decision_id = seed_decision(user.id)

    body = _get(integration_client, user, decision_id, language="ru").json()

    assert_matches_contract_schema(body, "ReportAutomatedDecisionResponse")
    assert body["title"] == "Пауза в приглашениях"
    assert body["metric"]["comparison_text"] == "3 из 3 жалоб за 30 дней"
    assert body["how_to_lift"].startswith("Будет снято ")
    assert body["ends_at"] is not None


def test_a_filed_appeal_and_a_lifted_decision_are_shown(
    integration_client: TestClient, integration_settings: Any
) -> None:
    user = new_user(integration_client, integration_settings)
    decision_id = seed_decision(user.id)
    appeal = seed_case(
        reporter_user_id=user.id,
        kind="appeal",
        category="r15",
        appeal_subject_type="automated_decision",
        appeal_of_automated_decision_id=decision_id,
        status="triaged",
    )
    lifted = seed_decision(
        user.id,
        decision_type="approval_only_joining",
        metric_name="attendance_last_10_confirmed",
        unit="percent",
        threshold=50,
        metric_value=40,
        ends_at=None,
        status="lifted",
        lifted_at=datetime.now(UTC),
        lift_reason="metric_recovered",
    )

    open_body = _get(integration_client, user, decision_id).json()
    lifted_body = _get(integration_client, user, lifted).json()

    assert open_body["appeal_case_id"] == str(appeal) and open_body["can_appeal"] is False
    assert open_body["appeal_status"] == "in_review"
    assert lifted_body["status"] == "lifted" and lifted_body["lift_reason"] == "metric_recovered"
    assert lifted_body["can_appeal"] is False and lifted_body["lifted_at"] is not None
    assert_matches_contract_schema(lifted_body, "ReportAutomatedDecisionResponse")


def test_another_users_or_an_unknown_decision_is_not_found(
    integration_client: TestClient, integration_settings: Any
) -> None:
    owner = new_user(integration_client, integration_settings)
    stranger = new_user(integration_client, integration_settings)
    decision_id = seed_decision(owner.id)

    for response in (
        _get(integration_client, stranger, decision_id),
        _get(integration_client, owner, uuid4()),
    ):
        assert_error_response(
            response, status=404, error_code="REPORT_AUTOMATED_DECISION_NOT_FOUND"
        )
    assert _get(integration_client, owner, "x").status_code == 422
    assert (
        integration_client.get(f"/v1/reports/automated-decisions/{decision_id}").status_code == 401
    )


def test_a_banned_account_in_a_restricted_session_can_read_its_notice(
    integration_client: TestClient, integration_settings: Any
) -> None:
    banned = create_authenticated_user(
        integration_client, integration_settings, status=UserStatus.BANNED
    )
    decision_id = seed_decision(banned.id)

    response = _get(integration_client, banned, decision_id)

    assert response.status_code == 200, response.text
    assert (datetime.fromisoformat(response.json()["applied_at"]) - datetime.now(UTC)) < timedelta(
        minutes=1
    )
