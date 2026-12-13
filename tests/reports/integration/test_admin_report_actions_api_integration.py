"""Staff moderation actions over HTTP and PostgreSQL (story 10-17; BRQ-13 S2 steps 1-4, R6,
A5, A10, AC6)."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.outbox.models import OutboxEventModel
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from tests.auth.staff_harness import Staff
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, run_db_operation
from tests.reports.integration.reports_support import seed_case, seed_user

pytestmark = pytest.mark.integration

ACTIONS = "/v1/admin/reports/actions"


def _headers(client: TestClient, staff: Staff) -> dict[str, str]:
    response = staff.sign_in(client)
    assert response.status_code == 200
    return auth_headers(response.json()["access_token"])


def _request(case_id: UUID | None, target_id: UUID, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "case_id": None if case_id is None else str(case_id),
        "action_type": "suspend",
        "target_type": "user",
        "target_id": str(target_id),
        "rule_code": "P7",
        "reason": "Repeated insults towards participants after a warning.",
        "severity": "s2",
        "restriction_kind": None,
        "duration_days": 14,
        "is_interim": False,
        "is_suspected_minor": False,
        "reverts_action_id": None,
        "automated_decision_id": None,
        "evidence_ref": None,
        "authority_order_ref": None,
        "expected_target_state": None,
        "review_round": None,
    }
    body.update(overrides)
    return body


def _events(action_id: UUID) -> list[str]:
    async def read(session: Any) -> list[str]:
        rows = await session.execute(
            select(OutboxEventModel.name)
            .where(OutboxEventModel.aggregate_id == action_id)
            .order_by(OutboxEventModel.aggregate_seq)
        )
        return list(rows.scalars())

    return run_db_operation(read)


def _audit_actions(action_id: UUID) -> list[str]:
    async def read(session: Any) -> list[str]:
        rows = await session.execute(
            select(AuditActionEntryModel.action).where(AuditActionEntryModel.object_id == action_id)
        )
        return list(rows.scalars())

    return run_db_operation(read)


def test_a_suspension_is_applied_audited_listed_and_restored(
    integration_client: TestClient,
) -> None:
    subject = seed_user()
    case_id = seed_case(reporter_user_id=seed_user(), target_owner_user_id=subject)
    moderator = _headers(integration_client, Staff("moderator"))

    created = integration_client.post(ACTIONS, json=_request(case_id, subject), headers=moderator)

    assert created.status_code == 201, created.text
    body = created.json()
    action_id = UUID(body["moderation_action_id"])
    assert (body["status"], body["actor_kind"], body["subject"]["user_id"]) == (
        "active",
        "staff",
        str(subject),
    )
    assert body["actor"] is not None and body["appeal_until"] is not None
    assert _events(action_id) == ["reports.moderation_action.applied"]
    assert _audit_actions(action_id) == ["reports.action.suspend"]

    support = _headers(integration_client, Staff("support"))
    listed = integration_client.get(
        ACTIONS, params={"subject_user_id": str(subject), "status": "active"}, headers=support
    )
    assert listed.status_code == 200, listed.text
    assert [item["moderation_action_id"] for item in listed.json()["items"]] == [str(action_id)]
    forbidden = integration_client.post(ACTIONS, json=_request(case_id, subject), headers=support)
    assert forbidden.status_code == 403

    restored = integration_client.post(
        ACTIONS,
        json=_request(
            case_id,
            subject,
            action_type="restore",
            rule_code=None,
            reason=None,
            duration_days=None,
            reverts_action_id=str(action_id),
            restore_reason="moderator_lifted",
        ),
        headers=moderator,
    )
    assert restored.status_code == 201, restored.text
    restore_id = UUID(restored.json()["moderation_action_id"])
    assert _events(restore_id) == ["reports.moderation_action.reverted"]

    read = integration_client.get(f"{ACTIONS}/{action_id}", headers=support)
    assert read.status_code == 200, read.text
    assert (read.json()["status"], read.json()["reverted_by_action_id"]) == (
        "reverted",
        str(restore_id),
    )
    again = integration_client.post(
        ACTIONS,
        json=_request(
            case_id,
            subject,
            action_type="restore",
            rule_code=None,
            reason=None,
            duration_days=None,
            reverts_action_id=str(action_id),
        ),
        headers=moderator,
    )
    assert_error_response(again, status=409, error_code="ADMIN_REPORT_ACTION_ALREADY_REVERTED")


def test_a_non_s1_ban_is_scheduled_without_an_effect_yet(integration_client: TestClient) -> None:
    subject = seed_user()
    case_id = seed_case(
        reporter_user_id=seed_user(),
        target_owner_user_id=subject,
        severity="s2",
        triaged_at=datetime.now(UTC),
    )

    created = integration_client.post(
        ACTIONS,
        json=_request(case_id, subject, action_type="ban", duration_days=None, severity="s2"),
        headers=_headers(integration_client, Staff("admin")),
    )

    assert created.status_code == 201, created.text
    assert created.json()["status"] == "scheduled"
    assert _events(UUID(created.json()["moderation_action_id"])) == []


@pytest.mark.parametrize(
    ("triaged", "requested", "status"), [("s1", "s4", "active"), ("s2", "s1", "scheduled")]
)
def test_a_ban_needs_a_triaged_case_and_takes_its_severity(
    integration_client: TestClient, triaged: str, requested: str, status: str
) -> None:
    subject = seed_user()
    case_id = seed_case(reporter_user_id=seed_user(), target_owner_user_id=subject)
    moderator = _headers(integration_client, Staff("moderator"))
    ban = _request(case_id, subject, action_type="ban", duration_days=None, severity=requested)

    untriaged = integration_client.post(ACTIONS, json=ban, headers=moderator)
    assert_error_response(untriaged, status=409, error_code="ADMIN_REPORT_TRIAGE_REQUIRED")
    listed = integration_client.get(ACTIONS, params={"case_id": str(case_id)}, headers=moderator)
    assert listed.json()["items"] == []

    triage = integration_client.post(
        f"/v1/admin/reports/cases/{case_id}/triage",
        json={"severity": triaged, "note": None},
        headers=moderator,
    )
    assert triage.status_code == 200, triage.text
    assert triage.json()["triaged_at"] is not None
    created = integration_client.post(ACTIONS, json=ban, headers=moderator)

    assert created.status_code == 201, created.text
    assert (created.json()["severity"], created.json()["status"]) == (triaged, status)


def test_refused_actions_write_nothing(integration_client: TestClient) -> None:
    subject = seed_user()
    case_id = seed_case(reporter_user_id=seed_user(), target_owner_user_id=subject)
    closed_id = seed_case(
        reporter_user_id=seed_user(), target_owner_user_id=subject, status="closed"
    )
    moderator = _headers(integration_client, Staff("moderator"))

    no_rule = integration_client.post(
        ACTIONS, json=_request(case_id, subject, rule_code=None), headers=moderator
    )
    assert_error_response(no_rule, status=422, error_code="ADMIN_REPORT_RULE_REQUIRED")
    too_long = integration_client.post(
        ACTIONS,
        json=_request(
            case_id,
            subject,
            action_type="restrict",
            restriction_kind="approval_only_joining",
            duration_days=60,
        ),
        headers=moderator,
    )
    assert_error_response(too_long, status=422, error_code="ADMIN_REPORT_DURATION_INVALID")
    no_case = integration_client.post(ACTIONS, json=_request(None, subject), headers=moderator)
    assert_error_response(no_case, status=422, error_code="ADMIN_REPORT_CASE_REQUIRED")
    closed = integration_client.post(ACTIONS, json=_request(closed_id, subject), headers=moderator)
    assert_error_response(closed, status=409, error_code="ADMIN_REPORT_CASE_CLOSED")
    unknown = integration_client.post(ACTIONS, json=_request(case_id, uuid4()), headers=moderator)
    assert_error_response(unknown, status=404, error_code="ADMIN_REPORT_TARGET_NOT_FOUND")
    missing = integration_client.get(f"{ACTIONS}/{uuid4()}", headers=moderator)
    assert_error_response(missing, status=404, error_code="REPORT_DECISION_NOT_FOUND")
    listed = integration_client.get(ACTIONS, params={"case_id": str(case_id)}, headers=moderator)
    assert listed.json()["items"] == []
