"""`admin_incidents_create_incident`, `_list_incidents` and `_get_incident` through the real app and
the migrated tables (story 23-2; BRQ-13 S5 steps 1-2, R6, R10, AC11; Q-INCIDENTS-3): numbering,
the working-day countdown, the outbox event, the audit entry, the role guard and the server-side
overdue flag."""

import logging
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.outbox.models import OutboxEventModel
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

ALMATY = ZoneInfo("Asia/Almaty")
DESCRIPTION = "Export link reached by a third party, phone +77001234567 inside"
INCIDENTS = "/v1/admin/incidents"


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


def _body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "title": "Leaked export",
        "description": DESCRIPTION,
        "discovered_at": "2026-11-25T10:00:00+05:00",  # a Wednesday
        "responsible_person": "Responsible Person",
        "systems": ["backend", "s3"],
        "data_categories": ["phone"],
        "subjects_count_estimate": 12,
        "consequences": "Phone numbers exposed",
    }
    body.update(overrides)
    return body


def _year() -> int:
    return datetime.now(ALMATY).year


def _incident_count() -> int:
    async def read(session: AsyncSession) -> int:
        return int(await session.scalar(select(func.count()).select_from(IncidentModel)) or 0)

    return run_db_operation(read)


def _outbox(incident_id: UUID) -> list[OutboxEventModel]:
    async def read(session: AsyncSession) -> list[OutboxEventModel]:
        rows = await session.scalars(
            select(OutboxEventModel).where(OutboxEventModel.aggregate_id == incident_id)
        )
        return list(rows)

    return run_db_operation(read)


def _audits(incident_id: UUID) -> list[AuditActionEntryModel]:
    async def read(session: AsyncSession) -> list[AuditActionEntryModel]:
        rows = await session.scalars(
            select(AuditActionEntryModel).where(AuditActionEntryModel.object_id == incident_id)
        )
        return list(rows)

    return run_db_operation(read)


def _add_step(incident_id: UUID, recorded_by: UUID, kind: str, done_at: datetime) -> None:
    async def write(session: AsyncSession) -> None:
        session.add(
            IncidentStepModel(
                incident_id=incident_id,
                kind=kind,
                done_at=done_at,
                note="Link revoked",
                evidence_ref="ticket-1",
                classification="personal_data_breach" if kind == "assess" else None,
                recorded_by=recorded_by,
                recorded_at=done_at,
            )
        )
        await session.commit()

    run_db_operation(write)


def test_an_admin_registers_an_incident_and_the_countdown_ends_the_next_working_day(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    staff, headers = _staff(client, "admin")
    caplog.set_level(logging.DEBUG)

    response = client.post(INCIDENTS, headers=headers, json=_body())

    assert response.status_code == 201, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminIncidentResponse")
    assert body["incident_number"] == f"INC-{_year()}-001"
    assert body["status"] == "open"
    assert body["classification"] == "undetermined"
    assert datetime.fromisoformat(body["discovered_at"]) == datetime(
        2026, 11, 25, 10, 0, tzinfo=ALMATY
    )
    # AC11: 10:00 on a working day → 10:00 on the next working day.
    assert datetime.fromisoformat(body["authority_due_at"]) == datetime(
        2026, 11, 26, 10, 0, tzinfo=ALMATY
    )
    assert body["is_authority_overdue"] is True
    assert body["registered_by"] == {
        "user_id": str(staff.user_id),
        "display_name": staff.display_name,
    }
    assert body["systems"] == ["backend", "s3"]
    assert [item["kind"] for item in body["checklist"]] == [
        "contain",
        "assess",
        "notify_authority",
        "notify_users",
        "remediate",
        "document",
    ]
    assert body["steps"] == [] and body["user_notices"] == []
    incident_id = UUID(body["incident_id"])
    [event] = _outbox(incident_id)
    assert (event.name, event.version) == ("incidents.incident.registered", 1)
    assert event.payload == {
        "incident_id": str(incident_id),
        "incident_number": body["incident_number"],
        "discovered_at": "2026-11-25T05:00:00+00:00",
        "authority_due_at": "2026-11-26T05:00:00+00:00",
    }
    [audit] = _audits(incident_id)
    assert audit.action == "incidents.incident.create"
    assert audit.module == "incidents"
    assert audit.actor_id == staff.user_id
    assert DESCRIPTION not in caplog.text
    assert "Leaked export" not in caplog.text


def test_a_friday_incident_is_due_on_monday_and_a_refused_one_takes_no_number(
    client: TestClient,
) -> None:
    _, headers = _staff(client, "super_admin")

    first = client.post(INCIDENTS, headers=headers, json=_body())
    refused = client.post(
        INCIDENTS,
        headers=headers,
        json=_body(discovered_at=(datetime.now(UTC) + timedelta(hours=1)).isoformat()),
    )
    friday = client.post(
        INCIDENTS, headers=headers, json=_body(discovered_at="2026-11-27T10:00:00+05:00")
    )

    assert first.status_code == 201 and friday.status_code == 201, friday.text
    assert_error_response(refused, status=422, error_code="INCIDENT_DISCOVERED_IN_FUTURE")
    assert friday.json()["incident_number"] == f"INC-{_year()}-002"
    assert datetime.fromisoformat(friday.json()["authority_due_at"]) == datetime(
        2026, 11, 30, 10, 0, tzinfo=ALMATY
    )
    assert _incident_count() == 2


def test_a_discovery_time_without_offset_or_an_empty_system_list_is_refused(
    client: TestClient,
) -> None:
    _, headers = _staff(client, "admin")

    naive = client.post(INCIDENTS, headers=headers, json=_body(discovered_at="2026-11-25T10:00"))
    no_systems = client.post(INCIDENTS, headers=headers, json=_body(systems=[]))

    assert naive.status_code == 422
    assert no_systems.status_code == 422
    assert _incident_count() == 0


def test_the_list_filters_by_status_sorts_and_flags_overdue_from_the_server_clock(
    client: TestClient,
) -> None:
    _, headers = _staff(client, "admin")
    old = client.post(INCIDENTS, headers=headers, json=_body()).json()
    recent = client.post(
        INCIDENTS,
        headers=headers,
        json=_body(discovered_at=datetime.now(UTC).isoformat()),
    ).json()

    by_discovery = client.get(INCIDENTS, headers=headers)
    by_due_ascending = client.get(
        INCIDENTS,
        headers=headers,
        params={"sort_key": "authority_due_at", "sorting_method": "asc"},
    )
    closed_only = client.get(INCIDENTS, headers=headers, params={"status": "closed"})
    bad_sort = client.get(INCIDENTS, headers=headers, params={"sort_key": "title"})
    bad_status = client.get(INCIDENTS, headers=headers, params={"status": "lost"})

    assert by_discovery.status_code == 200, by_discovery.text
    page = by_discovery.json()
    assert_matches_contract_schema(page, "AdminIncidentPageResponse")
    assert [item["incident_id"] for item in page["items"]] == [
        recent["incident_id"],
        old["incident_id"],
    ]
    assert page["pagination"]["total_items"] == 2
    flags = {item["incident_id"]: item["is_authority_overdue"] for item in page["items"]}
    assert flags == {old["incident_id"]: True, recent["incident_id"]: False}
    assert [item["incident_id"] for item in by_due_ascending.json()["items"]] == [
        old["incident_id"],
        recent["incident_id"],
    ]
    assert closed_only.json()["items"] == []
    assert_error_response(bad_sort, status=422, error_code="INVALID_SORT_KEY")
    assert bad_status.status_code == 422


def test_the_incident_shows_its_steps_checklist_and_staff_names(client: TestClient) -> None:
    staff, headers = _staff(client, "admin")
    created = client.post(INCIDENTS, headers=headers, json=_body()).json()
    incident_id = UUID(created["incident_id"])
    contained_at = datetime(2026, 11, 25, 6, 0, tzinfo=UTC)
    _add_step(incident_id, staff.user_id, "contain", contained_at)
    _add_step(incident_id, uuid4(), "note", contained_at + timedelta(minutes=5))

    response = client.get(f"{INCIDENTS}/{incident_id}", headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminIncidentResponse")
    assert body["description"] == DESCRIPTION
    contain = body["checklist"][0]
    assert contain["kind"] == "contain" and contain["done"] is True
    assert datetime.fromisoformat(contain["done_at"]) == contained_at
    assert [step["kind"] for step in body["steps"]] == ["contain", "note"]
    assert body["steps"][0]["recorded_by"]["display_name"] == staff.display_name
    # A staff id the users module does not know is shown as a deleted user, not an error.
    assert body["steps"][1]["recorded_by"]["display_name"] == "Удалённый пользователь"


def test_an_unknown_incident_is_not_found(client: TestClient) -> None:
    _, headers = _staff(client, "admin")

    response = client.get(f"{INCIDENTS}/{uuid4()}", headers=headers)

    assert_error_response(response, status=404, error_code="INCIDENT_NOT_FOUND")


@pytest.mark.parametrize("role", ["moderator", "support"])
def test_moderator_and_support_cannot_read_or_register_incidents(
    client: TestClient, role: str
) -> None:
    _, headers = _staff(client, role)

    responses = [
        client.get(INCIDENTS, headers=headers),
        client.post(INCIDENTS, headers=headers, json=_body()),
        client.get(f"{INCIDENTS}/{uuid4()}", headers=headers),
    ]

    for response in responses:
        assert_error_response(response, status=403, error_code="FORBIDDEN")
    assert _incident_count() == 0


def test_a_request_without_a_staff_token_is_unauthorized(client: TestClient) -> None:
    assert client.get(INCIDENTS).status_code == 401
    assert client.post(INCIDENTS, json=_body()).status_code == 401


@pytest.mark.parametrize(
    "overrides",
    [
        {"title": "Leaked\u0000 export"},
        {"description": f"{DESCRIPTION}\u0000"},
        {"responsible_person": "Responsible\u0000 Person"},
        {"systems": ["backend", "s3\u0000"]},
        {"data_categories": ["pho\u0000ne"]},
        {"consequences": "Phone\u0000 numbers exposed"},
    ],
)
def test_a_nul_character_in_any_text_is_a_validation_error(
    client: TestClient, overrides: dict[str, Any]
) -> None:
    _, headers = _staff(client, "admin")

    response = client.post(INCIDENTS, headers=headers, json=_body(**overrides))

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert _incident_count() == 0
