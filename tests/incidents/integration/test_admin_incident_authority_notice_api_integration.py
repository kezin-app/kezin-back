"""`admin_incidents_get_authority_notice` through the real app and the migrated tables (story 23-4;
BRQ-13 S5 step 2, R10; Q-INCIDENTS-3): the prefilled ru and kk texts, no side effect, the role
guard."""

from collections.abc import Generator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.outbox.models import OutboxEventModel
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from app.modules.incidents.infrastructure.persistence.sqlalchemy_models import (
    IncidentStepModel,
    IncidentUserNoticeModel,
)
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, run_db_operation
from tests.sms_sign_in import discard_sms, restore_sms

pytestmark = pytest.mark.integration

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


def _body() -> dict[str, Any]:
    return {
        "title": "Leaked export",
        "description": "Export link reached by a third party",
        "discovered_at": "2026-11-25T10:00:00+05:00",
        "responsible_person": "Responsible Person",
        "systems": ["s3"],
        "data_categories": ["phone"],
        "subjects_count_estimate": 12,
        "consequences": None,
    }


def _add_contain_and_notice(incident_id: UUID, staff_id: UUID) -> None:
    async def write(session: AsyncSession) -> None:
        session.add(
            IncidentStepModel(
                incident_id=incident_id,
                kind="contain",
                done_at=datetime(2026, 11, 25, 6, 0, tzinfo=UTC),
                note="Link revoked",
                evidence_ref=None,
                classification=None,
                recorded_by=staff_id,
                recorded_at=datetime(2026, 11, 25, 6, 0, tzinfo=UTC),
            )
        )
        session.add(
            IncidentUserNoticeModel(
                incident_id=incident_id,
                audience="listed_users",
                user_ids=[uuid4()],
                recipients_count=1,
                channels=["in_app", "push"],
                texts={"ru": "r", "kk": "k", "en": "e"},
                sent_at=datetime(2026, 11, 25, 8, 0, tzinfo=UTC),
                sent_by=staff_id,
            )
        )
        await session.commit()

    run_db_operation(write)


def _row_counts(incident_id: UUID) -> tuple[int, int, int, int]:
    async def read(session: AsyncSession) -> tuple[int, int, int, int]:
        async def count(model: Any, column: Any) -> int:
            query = select(func.count()).select_from(model).where(column == incident_id)
            return int(await session.scalar(query) or 0)

        return (
            await count(IncidentStepModel, IncidentStepModel.incident_id),
            await count(IncidentUserNoticeModel, IncidentUserNoticeModel.incident_id),
            await count(OutboxEventModel, OutboxEventModel.aggregate_id),
            await count(AuditActionEntryModel, AuditActionEntryModel.object_id),
        )

    return run_db_operation(read)


def test_an_admin_gets_the_prefilled_notice_and_nothing_is_written(client: TestClient) -> None:
    staff, headers = _staff(client, "super_admin")
    created = client.post(INCIDENTS, headers=headers, json=_body()).json()
    incident_id = UUID(created["incident_id"])
    _add_contain_and_notice(incident_id, staff.user_id)
    before = _row_counts(incident_id)

    response = client.get(f"{INCIDENTS}/{incident_id}/authority-notice", headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminIncidentAuthorityNoticeResponse")
    assert body["incident_id"] == str(incident_id)
    assert body["operator_name"] == "[FOUNDER FULL NAME]"
    assert body["operator_contact"] == "[CONTACT EMAIL]"
    ru, kk = body["texts"]["ru"], body["texts"]["kk"]
    assert f"Номер инцидента: {created['incident_number']}" in ru
    assert "3. Дата и время обнаружения: 25.11.2026 10:00 (время Алматы)." in ru
    assert "7. Вероятные последствия: пока не определено." in ru
    assert "- 25.11.2026 11:00: локализация инцидента; Link revoked" in ru
    assert "- 25.11.2026 13:00: в приложении, push-уведомление; получателей: 1." in ru
    assert "Инцидент нөмірі" in kk and "Link revoked" in kk
    assert _row_counts(incident_id) == before


def test_an_unknown_incident_is_not_found(client: TestClient) -> None:
    _, headers = _staff(client, "admin")

    response = client.get(f"{INCIDENTS}/{uuid4()}/authority-notice", headers=headers)

    assert_error_response(response, status=404, error_code="INCIDENT_NOT_FOUND")


@pytest.mark.parametrize("role", ["moderator", "support"])
def test_moderator_and_support_cannot_read_the_notice(client: TestClient, role: str) -> None:
    _, admin_headers = _staff(client, "admin")
    incident_id = client.post(INCIDENTS, headers=admin_headers, json=_body()).json()["incident_id"]
    _, headers = _staff(client, role)

    response = client.get(f"{INCIDENTS}/{incident_id}/authority-notice", headers=headers)

    assert_error_response(response, status=403, error_code="FORBIDDEN")


def test_a_request_without_a_staff_token_is_unauthorized(client: TestClient) -> None:
    assert client.get(f"{INCIDENTS}/{uuid4()}/authority-notice").status_code == 401
