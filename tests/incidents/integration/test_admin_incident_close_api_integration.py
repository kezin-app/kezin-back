"""`admin_incidents_close_incident` through the real app and the migrated tables (story 23-6;
BRQ-13 S5 step 4, A14, R6, 4.6; SPEC CAP-7, DEC-I6; Q-INCIDENTS-3): a complete breach and a
not-a-breach close, the incomplete refusals, the closed refusal (also by the database trigger),
the outbox event, the audit entry and the role guard."""

import logging
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.outbox.models import OutboxEventModel
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from app.modules.incidents.infrastructure.persistence.sqlalchemy_models import IncidentModel
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, run_db_operation
from tests.sms_sign_in import discard_sms, restore_sms

pytestmark = pytest.mark.integration

INCIDENTS = "/v1/admin/incidents"
ROOT_CAUSE = "Export link forwarded to +77001234567 by mistake"
FIX = "Export links now expire after one hour"
JUSTIFICATION = "Only synthetic test accounts were in the export"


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
    response = client.post(
        INCIDENTS,
        headers=headers,
        json={
            "title": "Leaked export",
            "description": "Export link reached by a third party",
            "discovered_at": (datetime.now(UTC) - timedelta(hours=3)).isoformat(),
            "responsible_person": "Responsible Person",
            "systems": ["backend"],
            "data_categories": ["phone"],
            "subjects_count_estimate": 12,
            "consequences": None,
        },
    )
    assert response.status_code == 201, response.text
    return str(response.json()["incident_id"])


def _step(
    client: TestClient,
    headers: dict[str, str],
    incident_id: str,
    kind: str,
    classification: str | None = None,
) -> None:
    response = client.post(
        f"{INCIDENTS}/{incident_id}/steps",
        headers=headers,
        json={
            "kind": kind,
            "done_at": (datetime.now(UTC) - timedelta(minutes=10)).isoformat(),
            "note": None,
            "evidence_ref": None,
            "classification": classification,
        },
    )
    assert response.status_code == 201, response.text


def _close(
    client: TestClient,
    headers: dict[str, str],
    incident_id: str,
    justification: str | None = None,
    **overrides: Any,
) -> Any:
    body: dict[str, Any] = {
        "root_cause": ROOT_CAUSE,
        "fix": FIX,
        "not_breach_justification": justification,
    }
    body.update(overrides)
    return client.post(f"{INCIDENTS}/{incident_id}/close", headers=headers, json=body)


def _notify_users(client: TestClient, headers: dict[str, str], incident_id: str) -> None:
    response = client.post(
        f"{INCIDENTS}/{incident_id}/user-notices",
        headers=headers,
        json={
            "audience": "listed_users",
            "user_ids": [str(uuid4())],
            "channels": ["in_app"],
            "texts": {
                "ru": "Текст уведомления",
                "kk": "Хабарлама мәтіні",
                "en": "Notice text",
            },
        },
    )
    assert response.status_code == 202, response.text


def _row(incident_id: str) -> IncidentModel:
    async def read(session: AsyncSession) -> IncidentModel:
        model = await session.get(IncidentModel, UUID(incident_id))
        assert model is not None
        return model

    return run_db_operation(read)


def _events(incident_id: str, name: str) -> list[OutboxEventModel]:
    async def read(session: AsyncSession) -> list[OutboxEventModel]:
        rows = await session.scalars(
            select(OutboxEventModel).where(
                OutboxEventModel.aggregate_id == UUID(incident_id),
                OutboxEventModel.name == name,
            )
        )
        return list(rows)

    return run_db_operation(read)


def _close_audits(incident_id: str) -> list[AuditActionEntryModel]:
    async def read(session: AsyncSession) -> list[AuditActionEntryModel]:
        rows = await session.scalars(
            select(AuditActionEntryModel).where(
                AuditActionEntryModel.object_id == UUID(incident_id),
                AuditActionEntryModel.action == "incidents.incident.close",
            )
        )
        return list(rows)

    return run_db_operation(read)


def _update_refused(incident_id: str, **values: Any) -> str:
    async def write(session: AsyncSession) -> str:
        with pytest.raises(DBAPIError) as raised:
            await session.execute(
                update(IncidentModel).where(IncidentModel.id == UUID(incident_id)).values(**values)
            )
        await session.rollback()
        return str(raised.value)

    return run_db_operation(write)


def _complete_breach(client: TestClient, headers: dict[str, str]) -> str:
    incident_id = _register(client, headers)
    _step(client, headers, incident_id, "contain")
    _step(client, headers, incident_id, "assess", "personal_data_breach")
    _step(client, headers, incident_id, "notify_authority")
    _notify_users(client, headers, incident_id)
    _step(client, headers, incident_id, "remediate")
    return incident_id


def test_a_complete_breach_closes_once_with_event_and_audit(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    staff, headers = _staff(client, "admin")
    incident_id = _complete_breach(client, headers)
    caplog.set_level(logging.DEBUG)

    response = _close(client, headers, incident_id, "Ignored for a breach")

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminIncidentResponse")
    assert body["status"] == "closed"
    assert body["root_cause"] == ROOT_CAUSE
    assert body["fix"] == FIX
    assert body["not_breach_justification"] is None
    assert body["closed_by"]["user_id"] == str(staff.user_id)
    closed_at = datetime.fromisoformat(body["closed_at"])
    [event] = _events(incident_id, "incidents.incident.closed")
    assert event.version == 1
    assert event.payload == {
        "incident_id": incident_id,
        "classification": "personal_data_breach",
        "closed_at": closed_at.astimezone(UTC).isoformat(),
    }
    [audit] = _close_audits(incident_id)
    assert audit.actor_id == staff.user_id
    assert audit.module == "incidents"
    assert ROOT_CAUSE not in caplog.text
    assert FIX not in caplog.text

    again = _close(client, headers, incident_id, root_cause="Another root cause")

    assert_error_response(again, status=409, error_code="INCIDENT_CLOSED")
    assert _row(incident_id).root_cause == ROOT_CAUSE
    assert len(_events(incident_id, "incidents.incident.closed")) == 1
    assert len(_close_audits(incident_id)) == 1


def test_the_database_refuses_any_change_of_a_closed_incident(client: TestClient) -> None:
    _, headers = _staff(client, "super_admin")
    incident_id = _register(client, headers)
    _step(client, headers, incident_id, "assess", "not_personal_data_breach")
    assert _close(client, headers, incident_id, JUSTIFICATION).status_code == 200

    for values in (
        {"root_cause": "Rewritten root cause"},
        {"fix": "Rewritten fix"},
        {"not_breach_justification": "Rewritten"},
        {"closed_at": datetime.now(UTC)},
        {"status": "remediated"},
    ):
        assert "the incident is closed" in _update_refused(incident_id, **values)
    row = _row(incident_id)
    assert (row.root_cause, row.fix, row.not_breach_justification) == (
        ROOT_CAUSE,
        FIX,
        JUSTIFICATION,
    )


@pytest.mark.parametrize("prepare", ["open", "contained"])
def test_a_not_a_breach_closes_from_an_early_status_with_its_justification(
    client: TestClient, prepare: str
) -> None:
    _, headers = _staff(client, "admin")
    incident_id = _register(client, headers)
    if prepare == "contained":
        _step(client, headers, incident_id, "contain")
    _step(client, headers, incident_id, "assess", "not_personal_data_breach")

    response = _close(client, headers, incident_id, JUSTIFICATION)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "closed"
    assert response.json()["not_breach_justification"] == JUSTIFICATION
    [event] = _events(incident_id, "incidents.incident.closed")
    assert event.payload["classification"] == "not_personal_data_breach"


def test_incomplete_closes_are_refused_and_write_nothing(client: TestClient) -> None:
    _, headers = _staff(client, "admin")
    undetermined = _register(client, headers)
    not_a_breach = _register(client, headers)
    _step(client, headers, not_a_breach, "assess", "not_personal_data_breach")
    breach_without_users = _register(client, headers)
    _step(client, headers, breach_without_users, "contain")
    _step(client, headers, breach_without_users, "assess", "personal_data_breach")
    _step(client, headers, breach_without_users, "notify_authority")
    _step(client, headers, breach_without_users, "remediate")
    breach_without_remediation = _register(client, headers)
    _step(client, headers, breach_without_remediation, "contain")
    _step(client, headers, breach_without_remediation, "assess", "personal_data_breach")
    _step(client, headers, breach_without_remediation, "notify_authority")
    _notify_users(client, headers, breach_without_remediation)

    responses = {
        undetermined: _close(client, headers, undetermined, JUSTIFICATION),
        not_a_breach: _close(client, headers, not_a_breach, "   "),
        breach_without_users: _close(client, headers, breach_without_users),
        breach_without_remediation: _close(client, headers, breach_without_remediation),
    }

    for incident_id, response in responses.items():
        assert_error_response(response, status=409, error_code="INCIDENT_STEPS_INCOMPLETE")
        row = _row(incident_id)
        assert row.status != "closed"
        assert (row.root_cause, row.fix, row.closed_at) == (None, None, None)
        assert _events(incident_id, "incidents.incident.closed") == []
        assert _close_audits(incident_id) == []


def test_a_short_root_cause_or_an_extra_field_is_a_validation_error(client: TestClient) -> None:
    _, headers = _staff(client, "admin")
    incident_id = _register(client, headers)
    _step(client, headers, incident_id, "assess", "not_personal_data_breach")

    responses = [
        _close(client, headers, incident_id, JUSTIFICATION, root_cause="abc"),
        _close(client, headers, incident_id, JUSTIFICATION, fix=""),
        _close(client, headers, incident_id, JUSTIFICATION, root_cause="      "),
        _close(client, headers, incident_id, JUSTIFICATION, fix=" \t\n  "),
        _close(client, headers, incident_id, JUSTIFICATION, closed_at="2026-12-01T00:00:00Z"),
    ]

    for response in responses:
        assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert _row(incident_id).status != "closed"


def test_an_unknown_incident_is_not_found(client: TestClient) -> None:
    _, headers = _staff(client, "admin")

    response = _close(client, headers, str(uuid4()), JUSTIFICATION)

    assert_error_response(response, status=404, error_code="INCIDENT_NOT_FOUND")


@pytest.mark.parametrize("role", ["moderator", "support"])
def test_moderator_and_support_cannot_close(client: TestClient, role: str) -> None:
    _, admin_headers = _staff(client, "admin")
    incident_id = _register(client, admin_headers)
    _step(client, admin_headers, incident_id, "assess", "not_personal_data_breach")
    _, headers = _staff(client, role)

    response = _close(client, headers, incident_id, JUSTIFICATION)

    assert_error_response(response, status=403, error_code="FORBIDDEN")
    assert _row(incident_id).status != "closed"


def test_a_request_without_a_staff_token_is_unauthorized(client: TestClient) -> None:
    response = client.post(
        f"{INCIDENTS}/{uuid4()}/close",
        json={"root_cause": ROOT_CAUSE, "fix": FIX, "not_breach_justification": None},
    )

    assert response.status_code == 401


@pytest.mark.parametrize(
    ("justification", "overrides"),
    [
        (JUSTIFICATION, {"root_cause": f"{ROOT_CAUSE}\u0000"}),
        (JUSTIFICATION, {"fix": f"{FIX}\u0000"}),
        (f"{JUSTIFICATION}\u0000", {}),
    ],
)
def test_a_nul_character_in_a_close_text_is_a_validation_error(
    client: TestClient, justification: str, overrides: dict[str, Any]
) -> None:
    _, headers = _staff(client, "admin")
    incident_id = _register(client, headers)
    _step(client, headers, incident_id, "assess", "not_personal_data_breach")

    response = _close(client, headers, incident_id, justification, **overrides)

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert _row(incident_id).status != "closed"
    assert _close_audits(incident_id) == []
