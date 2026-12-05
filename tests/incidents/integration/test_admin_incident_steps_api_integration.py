"""`admin_incidents_record_step` through the real app and the migrated tables (story 23-3;
BRQ-13 S5 steps 2-3, R6, A14, 4.6; Q-INCIDENTS-3): the checklist path open → contained →
authority_notified → remediated, the not-a-breach path, out-of-order and closed refusals, the
audit entry and the role guard."""

import logging
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from app.modules.incidents.infrastructure.persistence.sqlalchemy_models import (
    IncidentModel,
    IncidentStepModel,
)
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, run_db_operation
from tests.sms_sign_in import discard_sms, restore_sms

pytestmark = pytest.mark.integration

INCIDENTS = "/v1/admin/incidents"
NOTE = "Called the hosting provider, contact +77001234567"


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    restore_sms(integration_client.app)


def _staff(client: TestClient, role: str) -> tuple[Staff, dict[str, str]]:
    staff = Staff(role)
    response = staff.sign_in(client)
    assert response.status_code == 200
    return staff, auth_headers(response.json()["access_token"])


def _register(client: TestClient, headers: dict[str, str]) -> str:
    discovered_at = datetime.now(UTC) - timedelta(hours=3)
    response = client.post(
        INCIDENTS,
        headers=headers,
        json={
            "title": "Leaked export",
            "description": "Export link reached by a third party",
            "discovered_at": discovered_at.isoformat(),
            "responsible_person": "Responsible Person",
            "systems": ["backend"],
            "data_categories": ["phone"],
            "subjects_count_estimate": 12,
            "consequences": None,
        },
    )
    assert response.status_code == 201, response.text
    return str(response.json()["incident_id"])


def _step(kind: str, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "kind": kind,
        "done_at": (datetime.now(UTC) - timedelta(minutes=10)).isoformat(),
        "note": NOTE,
        "evidence_ref": "ticket-42",
        "classification": None,
    }
    body.update(overrides)
    return body


def _post(client: TestClient, headers: dict[str, str], incident_id: str, body: Any) -> Any:
    return client.post(f"{INCIDENTS}/{incident_id}/steps", headers=headers, json=body)


def _step_count(incident_id: str) -> int:
    async def read(session: AsyncSession) -> int:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(IncidentStepModel)
                .where(IncidentStepModel.incident_id == UUID(incident_id))
            )
            or 0
        )

    return run_db_operation(read)


def _audit_actions(incident_id: str) -> list[str]:
    async def read(session: AsyncSession) -> list[str]:
        rows = await session.scalars(
            select(AuditActionEntryModel.action)
            .where(AuditActionEntryModel.object_id == UUID(incident_id))
            .order_by(AuditActionEntryModel.occurred_at)
        )
        return list(rows)

    return run_db_operation(read)


def _close_directly(incident_id: str, closed_by: UUID) -> None:
    async def write(session: AsyncSession) -> None:
        await session.execute(
            update(IncidentModel)
            .where(IncidentModel.id == UUID(incident_id))
            .values(
                status="closed",
                closed_at=datetime.now(UTC),
                closed_by=closed_by,
                not_breach_justification="No personal data",
            )
        )
        await session.commit()

    run_db_operation(write)


def test_the_checklist_moves_the_status_forward_and_audits_each_step(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    staff, headers = _staff(client, "admin")
    incident_id = _register(client, headers)
    caplog.set_level(logging.DEBUG)

    contained = _post(client, headers, incident_id, _step("contain"))
    assessed = _post(
        client, headers, incident_id, _step("assess", classification="personal_data_breach")
    )
    notified_at = datetime.now(UTC) - timedelta(minutes=5)
    notified = _post(
        client,
        headers,
        incident_id,
        _step("notify_authority", done_at=notified_at.isoformat()),
    )
    remediated = _post(client, headers, incident_id, _step("remediate"))
    documented = _post(client, headers, incident_id, _step("document"))

    for response in (contained, assessed, notified, remediated, documented):
        assert response.status_code == 201, response.text
        assert_matches_contract_schema(response.json(), "AdminIncidentResponse")
    assert contained.json()["status"] == "contained"
    assert assessed.json()["status"] == "contained"
    assert assessed.json()["classification"] == "personal_data_breach"
    assert notified.json()["status"] == "authority_notified"
    assert datetime.fromisoformat(notified.json()["authority_notified_at"]) == notified_at
    assert notified.json()["is_authority_overdue"] is False
    assert remediated.json()["status"] == "remediated"
    body = documented.json()
    assert body["status"] == "remediated"
    assert [step["kind"] for step in body["steps"]] == [
        "contain",
        "assess",
        "notify_authority",
        "remediate",
        "document",
    ]
    assert body["steps"][1]["classification"] == "personal_data_breach"
    assert body["steps"][0]["recorded_by"]["user_id"] == str(staff.user_id)
    assert body["steps"][0]["note"] == NOTE
    done = {item["kind"]: item["done"] for item in body["checklist"]}
    assert done == {
        "contain": True,
        "assess": True,
        "notify_authority": True,
        "notify_users": False,
        "remediate": True,
        "document": True,
    }
    assert _audit_actions(incident_id).count("incidents.incident.record_step") == 5
    assert NOTE not in caplog.text


def test_a_not_a_breach_incident_is_remediated_without_the_authority(client: TestClient) -> None:
    _, headers = _staff(client, "super_admin")
    incident_id = _register(client, headers)

    _post(client, headers, incident_id, _step("contain"))
    _post(client, headers, incident_id, _step("assess", classification="not_personal_data_breach"))
    response = _post(client, headers, incident_id, _step("remediate"))

    assert response.status_code == 201, response.text
    assert response.json()["status"] == "remediated"
    assert response.json()["authority_notified_at"] is None


def test_a_correction_is_a_new_note_and_leaves_the_earlier_step_as_it_was(
    client: TestClient,
) -> None:
    _, headers = _staff(client, "admin")
    incident_id = _register(client, headers)
    first = _post(client, headers, incident_id, _step("contain", note="Revoked the link"))

    correction = _post(
        client, headers, incident_id, _step("note", note="Correction: revoked two links")
    )

    assert correction.status_code == 201
    steps = correction.json()["steps"]
    assert [step["kind"] for step in steps] == ["contain", "note"]
    assert steps[0] == first.json()["steps"][0]
    assert correction.json()["status"] == "contained"


def test_out_of_order_steps_are_refused_and_write_nothing(client: TestClient) -> None:
    _, headers = _staff(client, "admin")
    incident_id = _register(client, headers)

    early_remediation = _post(client, headers, incident_id, _step("remediate"))
    early_authority = _post(client, headers, incident_id, _step("notify_authority"))
    _post(client, headers, incident_id, _step("contain"))
    second_contain = _post(client, headers, incident_id, _step("contain"))

    for response in (early_remediation, early_authority, second_contain):
        assert_error_response(response, status=409, error_code="INCIDENT_STEP_ORDER_INVALID")
    assert _step_count(incident_id) == 1


@pytest.mark.parametrize("classification", [None, "undetermined"])
def test_assess_without_a_classification_is_refused(
    client: TestClient, classification: str | None
) -> None:
    _, headers = _staff(client, "admin")
    incident_id = _register(client, headers)

    response = _post(client, headers, incident_id, _step("assess", classification=classification))

    assert_error_response(response, status=422, error_code="INCIDENT_CLASSIFICATION_REQUIRED")
    assert _step_count(incident_id) == 0


def test_notify_users_a_future_time_or_a_missing_field_is_a_validation_error(
    client: TestClient,
) -> None:
    _, headers = _staff(client, "admin")
    incident_id = _register(client, headers)
    body_without_note = _step("contain")
    del body_without_note["note"]

    responses = [
        _post(client, headers, incident_id, _step("notify_users")),
        _post(
            client,
            headers,
            incident_id,
            _step("contain", done_at=(datetime.now(UTC) + timedelta(hours=1)).isoformat()),
        ),
        _post(client, headers, incident_id, _step("contain", done_at="2026-11-25T10:00:00")),
        _post(client, headers, incident_id, body_without_note),
    ]

    for response in responses:
        assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert _step_count(incident_id) == 0


def test_a_closed_incident_accepts_no_step(client: TestClient) -> None:
    staff, headers = _staff(client, "admin")
    incident_id = _register(client, headers)
    _close_directly(incident_id, staff.user_id)

    response = _post(client, headers, incident_id, _step("note"))

    assert_error_response(response, status=409, error_code="INCIDENT_CLOSED")
    assert _step_count(incident_id) == 0


def test_an_unknown_incident_is_not_found(client: TestClient) -> None:
    _, headers = _staff(client, "admin")

    response = _post(client, headers, str(uuid4()), _step("note"))

    assert_error_response(response, status=404, error_code="INCIDENT_NOT_FOUND")


@pytest.mark.parametrize("role", ["moderator", "support"])
def test_moderator_and_support_cannot_record_a_step(client: TestClient, role: str) -> None:
    _, admin_headers = _staff(client, "admin")
    incident_id = _register(client, admin_headers)
    _, headers = _staff(client, role)

    response = _post(client, headers, incident_id, _step("contain"))

    assert_error_response(response, status=403, error_code="FORBIDDEN")
    assert _step_count(incident_id) == 0


def test_a_request_without_a_staff_token_is_unauthorized(client: TestClient) -> None:
    assert client.post(f"{INCIDENTS}/{uuid4()}/steps", json=_step("note")).status_code == 401


@pytest.mark.parametrize(
    "overrides", [{"note": "Called\u0000 the provider"}, {"evidence_ref": "ticket\u0000-42"}]
)
def test_a_nul_character_in_the_note_or_evidence_is_a_validation_error(
    client: TestClient, overrides: dict[str, Any]
) -> None:
    _, headers = _staff(client, "admin")
    incident_id = _register(client, headers)

    response = _post(client, headers, incident_id, _step("contain", **overrides))

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert _step_count(incident_id) == 0
