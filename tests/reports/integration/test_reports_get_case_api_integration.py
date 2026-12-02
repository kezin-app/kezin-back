"""`reports_get_case` through the real app, database and auth (reports.yaml; BRQ-11 S2, R3, R4,
A8, AC5, AC12; BRQ-02 S8 step 4, AC14)."""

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
from tests.reports.integration.reports_support import answer_case, seed_case

pytestmark = pytest.mark.integration


def _get(client: TestClient, user: Any, case_id: UUID | str, language: str = "en") -> Any:
    return client.get(f"/v1/reports/cases/{case_id}", headers=headers_for(user, language))


def _report(client: TestClient, user: Any, target_id: UUID) -> dict[str, Any]:
    response = client.post(
        "/v1/reports",
        json={
            "target_type": "user",
            "target_id": str(target_id),
            "category": "r6",
            "description": "This person keeps writing to me after I asked them to stop.",
            "evidence_media_ids": [],
            "happened_offline": False,
            "offline_date": None,
            "contact_allowed": True,
            "is_depicted_person": False,
        },
        headers={**headers_for(user), "Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_a_reporter_sees_a_received_case_made_through_the_api(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    target = new_user(integration_client, integration_settings)
    created = _report(integration_client, reporter, target.id)

    response = _get(integration_client, reporter, created["case_id"])

    assert response.status_code == 200
    body = response.json()
    assert_matches_contract_schema(body, "ReportCaseResponse")
    assert body["case_number"] == created["case_number"] and body["kind"] == "report"
    assert (body["status"], body["can_appeal"]) == ("received", False)
    assert body["target"] == {
        "target_type": "user",
        "target_id": str(target.id),
        "title": "Seed User",
    }
    assert body["category"] == {"code": "r6", "label": "Harassment or stalking"}
    assert body["evidence"] == [] and body["reply"] is None
    assert [entry["status"] for entry in body["timeline"]] == ["received"]
    assert datetime.fromisoformat(body["due_at"]) == datetime.fromisoformat(created["due_at"])
    assert body["appeal_until"] is None and body["appeal_case_id"] is None
    assert body["appeal_of"] is None


def test_an_unknown_case_and_another_users_case_are_both_not_found(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    stranger = new_user(integration_client, integration_settings)
    case_id = seed_case(reporter_user_id=reporter.id)

    for response in (
        _get(integration_client, stranger, case_id),
        _get(integration_client, reporter, uuid4()),
    ):
        assert_error_response(response, status=404, error_code="REPORT_CASE_NOT_FOUND")
    assert _get(integration_client, reporter, "not-a-uuid").status_code == 422
    assert integration_client.get(f"/v1/reports/cases/{case_id}").status_code == 401


def test_the_reported_user_never_sees_the_case(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    target = new_user(integration_client, integration_settings)
    created = _report(integration_client, reporter, target.id)

    assert_error_response(
        _get(integration_client, target, created["case_id"]),
        status=404,
        error_code="REPORT_CASE_NOT_FOUND",
    )


def test_staff_opened_and_review_cases_are_not_visible_to_their_reporter_id(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    staff_case = seed_case(
        reporter_user_id=reporter.id, kind="staff_report", source="staff_registered"
    )

    assert_error_response(
        _get(integration_client, reporter, staff_case),
        status=404,
        error_code="REPORT_CASE_NOT_FOUND",
    )


def test_an_answered_report_shows_the_outcome_the_window_and_can_appeal(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    case_id = seed_case(reporter_user_id=reporter.id)
    replied = datetime.now(UTC) - timedelta(days=1)
    answer_case(case_id, replied_at=replied, appeal_until=replied + timedelta(days=14))

    body = _get(integration_client, reporter, case_id).json()

    assert_matches_contract_schema(body, "ReportCaseResponse")
    assert (body["status"], body["can_appeal"]) == ("answered", True)
    assert [entry["status"] for entry in body["timeline"]] == ["received", "in_review", "answered"]
    assert body["reply"]["outcome"] == "action_taken" and body["reply"]["appeal_outcome"] is None
    assert body["reply"]["text"].startswith("Thank you")
    assert datetime.fromisoformat(body["appeal_until"]) == replied + timedelta(days=14)


def test_an_elapsed_window_or_a_filed_appeal_ends_can_appeal(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    now = datetime.now(UTC)
    elapsed = seed_case(reporter_user_id=reporter.id, category="r7")
    answer_case(
        elapsed,
        outcome="no_violation_found",
        replied_at=now - timedelta(days=20),
        appeal_until=now - timedelta(days=6),
    )
    answered = seed_case(reporter_user_id=reporter.id, category="r8")
    answer_case(answered, replied_at=now - timedelta(days=1), appeal_until=now + timedelta(days=13))
    appeal = seed_case(
        reporter_user_id=reporter.id,
        kind="appeal",
        category="r15",
        appeal_of_case_id=answered,
        appeal_subject_type="case_reply",
    )

    elapsed_body = _get(integration_client, reporter, elapsed).json()
    answered_body = _get(integration_client, reporter, answered).json()
    appeal_body = _get(integration_client, reporter, appeal).json()

    assert elapsed_body["can_appeal"] is False
    assert elapsed_body["reply"]["outcome"] == "no_violation_found"
    assert answered_body["can_appeal"] is False and answered_body["appeal_case_id"] == str(appeal)
    assert_matches_contract_schema(appeal_body, "ReportCaseResponse")
    assert appeal_body["kind"] == "appeal" and appeal_body["appeal_until"] is None
    assert appeal_body["appeal_of"]["subject_type"] == "case_reply"
    assert appeal_body["appeal_of"]["subject_id"] == str(answered)
    assert appeal_body["appeal_of"]["title"].startswith("Case KZ-")


def test_a_banned_reporter_in_a_restricted_session_can_read_the_case(
    integration_client: TestClient, integration_settings: Any
) -> None:
    banned = create_authenticated_user(
        integration_client, integration_settings, status=UserStatus.BANNED
    )
    case_id = seed_case(reporter_user_id=banned.id)

    response = _get(integration_client, banned, case_id)

    assert response.status_code == 200, response.text
    assert response.json()["case_id"] == str(case_id)
    # Every other reports route stays closed to a restricted session.
    blocked = integration_client.post(
        "/v1/reports", json={}, headers={**headers_for(banned), "Idempotency-Key": str(uuid4())}
    )
    assert blocked.status_code == 403


def test_the_category_label_and_a_deleted_target_title_are_localized(
    integration_client: TestClient, integration_settings: Any
) -> None:
    reporter = new_user(integration_client, integration_settings)
    case_id = seed_case(
        reporter_user_id=reporter.id,
        target_type="platform",
        target_id=None,
        target_owner_user_id=None,
        category="r16",
    )

    body = _get(integration_client, reporter, case_id, language="ru").json()

    assert body["target"] == {"target_type": "platform", "target_id": None, "title": "Kezin"}
    assert body["category"]["label"] == "Другое"
