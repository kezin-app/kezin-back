"""`admin_incidents_notify_users` through the real app and the migrated tables (story 23-5;
BRQ-13 S5 step 3, R10, AC11, 4.6; Q-INCIDENTS-2, Q-INCIDENTS-3): the notice through the real
notifications `IncidentNoticeService` (story 20-12), the notice row, the `notify_users` step,
`users_notified_at`, the status, the audit entry, the refusals, a failing port that leaves nothing
behind, and the role guard. The real service counts only existing accounts, so a test that checks
the recipient count notifies seeded active users (story 23-8)."""

import logging
from collections.abc import Collection, Generator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_incident_notice_service
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from app.modules.incidents.infrastructure.persistence.sqlalchemy_models import (
    IncidentModel,
    IncidentStepModel,
    IncidentUserNoticeModel,
)
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, create_authenticated_user, run_db_operation
from tests.sms_sign_in import discard_sms, restore_sms

pytestmark = pytest.mark.integration

INCIDENTS = "/v1/admin/incidents"
TEXT_RU = "Произошла утечка, номер +77001234567"
TEXT_KK = "Деректер жылыстауы орын алды"
TEXT_EN = "A data leak happened"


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


def _step(client: TestClient, headers: dict[str, str], incident_id: str, kind: str) -> None:
    response = client.post(
        f"{INCIDENTS}/{incident_id}/steps",
        headers=headers,
        json={
            "kind": kind,
            "done_at": (datetime.now(UTC) - timedelta(minutes=10)).isoformat(),
            "note": None,
            "evidence_ref": None,
            "classification": None,
        },
    )
    assert response.status_code == 201, response.text


def _contained(client: TestClient, headers: dict[str, str]) -> str:
    incident_id = _register(client, headers)
    _step(client, headers, incident_id, "contain")
    return incident_id


def _notice(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "audience": "listed_users",
        "user_ids": [str(uuid4()), str(uuid4())],
        "channels": ["in_app", "push"],
        "texts": {"ru": TEXT_RU, "kk": TEXT_KK, "en": TEXT_EN},
    }
    body.update(overrides)
    return body


def _post(client: TestClient, headers: dict[str, str], incident_id: str, body: Any) -> Any:
    return client.post(f"{INCIDENTS}/{incident_id}/user-notices", headers=headers, json=body)


def _counts(incident_id: str) -> tuple[int, int]:
    """(notices, notify_users steps) of the incident."""

    async def read(session: AsyncSession) -> tuple[int, int]:
        notices = await session.scalar(
            select(func.count())
            .select_from(IncidentUserNoticeModel)
            .where(IncidentUserNoticeModel.incident_id == UUID(incident_id))
        )
        steps = await session.scalar(
            select(func.count())
            .select_from(IncidentStepModel)
            .where(
                IncidentStepModel.incident_id == UUID(incident_id),
                IncidentStepModel.kind == "notify_users",
            )
        )
        return int(notices or 0), int(steps or 0)

    return run_db_operation(read)


def _stored_notice(incident_id: str) -> IncidentUserNoticeModel:
    async def read(session: AsyncSession) -> IncidentUserNoticeModel:
        row = await session.scalar(
            select(IncidentUserNoticeModel).where(
                IncidentUserNoticeModel.incident_id == UUID(incident_id)
            )
        )
        assert row is not None
        return row

    return run_db_operation(read)


def _audit_details(incident_id: str, action: str) -> list[dict[str, Any]]:
    async def read(session: AsyncSession) -> list[dict[str, Any]]:
        rows = await session.scalars(
            select(AuditActionEntryModel).where(
                AuditActionEntryModel.object_id == UUID(incident_id),
                AuditActionEntryModel.action == action,
            )
        )
        return [dict(row.details or {}) for row in rows]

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


class _FailingNoticeService:
    async def send(
        self,
        session: AsyncSession,
        incident_id: UUID,
        audience: str,
        user_ids: Sequence[UUID],
        channels: Collection[str],
        texts: Mapping[str, str],
    ) -> int:
        raise RuntimeError("notifications down")


def test_a_notice_is_recorded_with_its_step_and_moves_the_status(
    client: TestClient, integration_settings: Any, caplog: pytest.LogCaptureFixture
) -> None:
    staff, headers = _staff(client, "admin")
    incident_id = _contained(client, headers)
    user_ids = [str(create_authenticated_user(client, integration_settings).id) for _ in range(2)]
    body = _notice(channels=["in_app", "push", "sms", "sms"], user_ids=[*user_ids, user_ids[0]])
    caplog.set_level(logging.DEBUG)

    response = _post(client, headers, incident_id, body)

    assert response.status_code == 202, response.text
    payload = response.json()
    assert_matches_contract_schema(payload, "AdminIncidentResponse")
    assert payload["status"] == "users_notified"
    assert payload["users_notified_at"] is not None
    [notice] = payload["user_notices"]
    assert notice["audience"] == "listed_users"
    assert notice["recipients_count"] == 2
    assert notice["channels"] == ["in_app", "push", "sms"]
    assert notice["sent_by"]["user_id"] == str(staff.user_id)
    assert notice["sent_at"] == payload["users_notified_at"]
    assert [step["kind"] for step in payload["steps"]] == ["contain", "notify_users"]
    done = {item["kind"]: item["done"] for item in payload["checklist"]}
    assert done["notify_users"] is True
    stored = _stored_notice(incident_id)
    assert [str(user_id) for user_id in stored.user_ids] == user_ids
    assert stored.texts == {"ru": TEXT_RU, "kk": TEXT_KK, "en": TEXT_EN}
    [details] = _audit_details(incident_id, "incidents.incident.notify_users")
    assert details["recipients_count"] == 2
    assert details["channels"] == ["in_app", "push", "sms"]
    assert f"incident_notice_sent incident_id={incident_id}" in caplog.text
    for secret in (TEXT_RU, TEXT_KK, TEXT_EN, *user_ids):
        assert secret not in caplog.text
        assert secret not in repr(details)


def test_all_active_users_after_the_authority(client: TestClient) -> None:
    _, headers = _staff(client, "super_admin")
    incident_id = _contained(client, headers)
    _step(client, headers, incident_id, "notify_authority")

    response = _post(
        client, headers, incident_id, _notice(audience="all_active_users", user_ids=[])
    )

    assert response.status_code == 202, response.text
    assert response.json()["status"] == "users_notified"
    assert response.json()["authority_notified_at"] is not None
    assert response.json()["user_notices"][0]["audience"] == "all_active_users"
    assert list(_stored_notice(incident_id).user_ids) == []


@pytest.mark.parametrize(
    "body",
    [
        _notice(texts={"ru": TEXT_RU, "kk": "  ", "en": TEXT_EN}),
        _notice(texts={"ru": "", "kk": TEXT_KK, "en": TEXT_EN}),
        _notice(user_ids=[]),
    ],
)
def test_missing_texts_or_users_are_refused(client: TestClient, body: dict[str, Any]) -> None:
    _, headers = _staff(client, "admin")
    incident_id = _contained(client, headers)

    response = _post(client, headers, incident_id, body)

    assert_error_response(response, status=422, error_code="INCIDENT_NOTICE_TEXT_MISSING")
    assert _counts(incident_id) == (0, 0)


@pytest.mark.parametrize(
    "body",
    [
        _notice(texts={"ru": TEXT_RU, "kk": TEXT_KK}),
        _notice(channels=[]),
        _notice(channels=["email"]),
        _notice(audience="all_active_users"),
        _notice(texts={"ru": TEXT_RU, "kk": TEXT_KK, "en": "x" * 1001}),
    ],
)
def test_a_malformed_request_is_a_validation_error(
    client: TestClient, body: dict[str, Any]
) -> None:
    _, headers = _staff(client, "admin")
    incident_id = _contained(client, headers)

    response = _post(client, headers, incident_id, body)

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert _counts(incident_id) == (0, 0)


def test_out_of_order_notices_are_refused(client: TestClient) -> None:
    _, headers = _staff(client, "admin")
    incident_id = _register(client, headers)

    before_containment = _post(client, headers, incident_id, _notice())
    _step(client, headers, incident_id, "contain")
    first = _post(client, headers, incident_id, _notice())
    second = _post(client, headers, incident_id, _notice())

    assert_error_response(before_containment, status=409, error_code="INCIDENT_STEP_ORDER_INVALID")
    assert first.status_code == 202, first.text
    assert_error_response(second, status=409, error_code="INCIDENT_STEP_ORDER_INVALID")
    assert _counts(incident_id) == (1, 1)


def test_a_closed_incident_accepts_no_notice(client: TestClient) -> None:
    staff, headers = _staff(client, "admin")
    incident_id = _contained(client, headers)
    _close_directly(incident_id, staff.user_id)

    response = _post(client, headers, incident_id, _notice())

    assert_error_response(response, status=409, error_code="INCIDENT_CLOSED")
    assert _counts(incident_id) == (0, 0)


def test_an_unknown_incident_is_not_found(client: TestClient) -> None:
    _, headers = _staff(client, "admin")

    response = _post(client, headers, str(uuid4()), _notice())

    assert_error_response(response, status=404, error_code="INCIDENT_NOT_FOUND")


def test_a_failing_port_leaves_no_notice_and_no_step(client: TestClient) -> None:
    _, headers = _staff(client, "admin")
    incident_id = _contained(client, headers)
    application: FastAPI = client.app  # type: ignore[assignment]
    application.dependency_overrides[get_incident_notice_service] = _FailingNoticeService
    try:
        response = _post(client, headers, incident_id, _notice())
    finally:
        application.dependency_overrides.pop(get_incident_notice_service, None)

    assert response.status_code == 500
    assert _counts(incident_id) == (0, 0)
    detail = client.get(f"{INCIDENTS}/{incident_id}", headers=headers).json()
    assert detail["status"] == "contained"
    assert detail["users_notified_at"] is None


@pytest.mark.parametrize("role", ["moderator", "support"])
def test_moderator_and_support_cannot_notify_users(client: TestClient, role: str) -> None:
    _, admin_headers = _staff(client, "admin")
    incident_id = _contained(client, admin_headers)
    _, headers = _staff(client, role)

    response = _post(client, headers, incident_id, _notice())

    assert_error_response(response, status=403, error_code="FORBIDDEN")
    assert _counts(incident_id) == (0, 0)


def test_a_request_without_a_staff_token_is_unauthorized(client: TestClient) -> None:
    assert client.post(f"{INCIDENTS}/{uuid4()}/user-notices", json=_notice()).status_code == 401


@pytest.mark.parametrize("language", ["ru", "kk", "en"])
def test_a_nul_character_in_a_notice_text_is_a_validation_error(
    client: TestClient, language: str
) -> None:
    _, headers = _staff(client, "admin")
    incident_id = _contained(client, headers)
    texts = {"ru": TEXT_RU, "kk": TEXT_KK, "en": TEXT_EN}
    texts[language] = f"{texts[language]}\u0000"

    response = _post(client, headers, incident_id, _notice(texts=texts))

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert _counts(incident_id) == (0, 0)
