"""Staff case detail, triage, assignment, registration and police reports over HTTP and
PostgreSQL (story 10-16; BRQ-13 S1 steps 1, 3-4, 4.3, R1, R6, R7, A9; BRQ-11 R5)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.modules.audits.infrastructure.persistence.sqlalchemy_models import (
    AuditAccessEntryModel,
    AuditActionEntryModel,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ReportCaseGroupModel,
    ReportCaseModel,
)
from tests.auth.staff_harness import Staff
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, create_authenticated_user, run_db_operation
from tests.reports.integration.reports_support import answer_case, seed_case

pytestmark = pytest.mark.integration

CASES = "/v1/admin/reports/cases"


def _headers(client: TestClient, staff: Staff) -> dict[str, str]:
    response = staff.sign_in(client)
    assert response.status_code == 200
    return auth_headers(response.json()["access_token"])


def _case(case_id: UUID) -> ReportCaseModel:
    async def read(session: Any) -> ReportCaseModel:
        return (
            await session.execute(select(ReportCaseModel).where(ReportCaseModel.id == case_id))
        ).scalar_one()

    return run_db_operation(read)


def _audit_actions(case_id: UUID) -> list[str]:
    async def read(session: Any) -> list[str]:
        rows = await session.execute(
            select(AuditActionEntryModel.action).where(AuditActionEntryModel.case_id == case_id)
        )
        return list(rows.scalars())

    return run_db_operation(read)


def _access_kinds(case_id: UUID) -> list[str]:
    async def read(session: Any) -> list[str]:
        rows = await session.execute(
            select(AuditAccessEntryModel.access_kind).where(
                AuditAccessEntryModel.object_id == case_id
            )
        )
        return list(rows.scalars())

    return run_db_operation(read)


def _group(subject_user_id: UUID) -> UUID:
    group_id = uuid4()

    async def insert(session: Any) -> None:
        session.add(
            ReportCaseGroupModel(
                id=group_id,
                kind="target",
                target_type="user",
                target_id=subject_user_id,
                subject_user_id=subject_user_id,
                nearest_due_at=datetime.now(UTC) + timedelta(days=10),
            )
        )
        await session.commit()

    run_db_operation(insert)
    return group_id


def test_a_registered_guest_complaint_counts_from_arrival_and_its_view_is_access_logged(
    integration_client: TestClient,
) -> None:
    received = datetime.now(UTC).replace(microsecond=0) - timedelta(days=3)
    moderator = _headers(integration_client, Staff("moderator"))

    registered = integration_client.post(
        CASES,
        json={
            "kind": "guest_complaint",
            "reporter_email": "guest@example.com",
            "received_at": received.isoformat(),
            "target_type": "platform",
            "target_id": None,
            "category": "r16",
            "description": "The guest wrote that the app shows a wrong page.",
        },
        headers=moderator,
    )

    assert registered.status_code == 201, registered.text
    case_id = UUID(registered.json()["case_id"])
    assert datetime.fromisoformat(registered.json()["due_at"]) == received + timedelta(days=20)
    stored = _case(case_id)
    assert (stored.source, stored.received_at) == ("staff_registered", received)
    assert _audit_actions(case_id) == ["reports.case.register"]

    detail = integration_client.get(
        f"{CASES}/{case_id}", headers=_headers(integration_client, Staff("support"))
    )

    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert (body["kind"], body["reporter_email"]) == ("guest_complaint", "guest@example.com")
    assert body["target"]["snapshot"] is None
    assert _access_kinds(case_id) == ["case_view"]


def test_registration_refuses_a_future_arrival_and_a_staff_report_with_an_e_mail(
    integration_client: TestClient,
) -> None:
    headers = _headers(integration_client, Staff("admin"))
    body = {
        "kind": "guest_complaint",
        "reporter_email": "guest@example.com",
        "received_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        "target_type": "platform",
        "target_id": None,
        "category": "r16",
        "description": "The guest wrote that the app shows a wrong page.",
    }

    future = integration_client.post(CASES, json=body, headers=headers)
    staff_with_email = integration_client.post(
        CASES, json={**body, "kind": "staff_report", "received_at": None}, headers=headers
    )

    assert_error_response(future, status=422, error_code="VALIDATION_FAILED")
    assert staff_with_email.status_code == 422


def test_triage_moves_the_case_and_recomputes_the_target_deadline(
    integration_client: TestClient,
) -> None:
    created = datetime.now(UTC).replace(microsecond=0) - timedelta(days=1)
    case_id = seed_case(reporter_user_id=uuid4(), created_at=created, severity="s3")
    closed = seed_case(reporter_user_id=uuid4(), status="closed")
    headers = _headers(integration_client, Staff("moderator"))

    triaged = integration_client.post(
        f"{CASES}/{case_id}/triage", json={"severity": "s1", "note": None}, headers=headers
    )
    refused = integration_client.post(
        f"{CASES}/{closed}/triage", json={"severity": "s2", "note": None}, headers=headers
    )

    assert triaged.status_code == 200, triaged.text
    body = triaged.json()
    assert (body["status"], body["severity"]) == ("triaged", "s1")
    assert body["triaged_at"] is not None
    target_due_at = datetime.fromisoformat(body["deadlines"]["target_due_at"])
    assert target_due_at == created + timedelta(days=5)
    assert datetime.fromisoformat(body["deadlines"]["legal_due_at"]) == created + timedelta(days=20)
    assert [entry["status"] for entry in body["timeline"]] == ["received", "triaged"]
    assert body["timeline"][1]["actor"]["role"] == "moderator"
    assert _audit_actions(case_id) == ["reports.case.triage"]
    assert_error_response(refused, status=409, error_code="ADMIN_REPORT_CASE_CLOSED")


@pytest.mark.parametrize("status", ["decided", "answered", "appealed"])
def test_triage_marks_the_severity_as_set_by_staff_in_every_open_status(
    integration_client: TestClient, status: str
) -> None:
    case_id = seed_case(
        reporter_user_id=uuid4(),
        status="decided" if status == "answered" else status,
        severity="s3",
    )
    if status == "answered":
        now = datetime.now(UTC)
        answer_case(case_id, replied_at=now, appeal_until=now + timedelta(days=14))
    headers = _headers(integration_client, Staff("moderator"))
    before = integration_client.get(f"{CASES}/{case_id}", headers=headers)

    triaged = integration_client.post(
        f"{CASES}/{case_id}/triage", json={"severity": "s2", "note": None}, headers=headers
    )

    assert before.json()["triaged_at"] is None
    assert triaged.status_code == 200, triaged.text
    assert (triaged.json()["status"], triaged.json()["severity"]) == (status, "s2")
    assert datetime.fromisoformat(triaged.json()["triaged_at"]) <= datetime.now(UTC)


def test_assignment_covers_the_open_group_and_checks_the_assignee(
    integration_client: TestClient,
) -> None:
    subject = uuid4()
    group_id = _group(subject)
    first = seed_case(reporter_user_id=uuid4(), target_owner_user_id=subject, group_id=group_id)
    second = seed_case(reporter_user_id=uuid4(), target_owner_user_id=subject, group_id=group_id)
    assignee = Staff("moderator")
    support = Staff("support")
    headers = _headers(integration_client, Staff("admin"))
    _headers(integration_client, assignee)
    _headers(integration_client, support)

    assigned = integration_client.put(
        f"{CASES}/{first}/assignee",
        json={"assignee_staff_id": str(assignee.user_id)},
        headers=headers,
    )
    invalid = integration_client.put(
        f"{CASES}/{first}/assignee",
        json={"assignee_staff_id": str(support.user_id)},
        headers=headers,
    )
    forbidden = integration_client.put(
        f"{CASES}/{first}/assignee",
        json={"assignee_staff_id": None},
        headers=_headers(integration_client, support),
    )

    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["assignee"]["user_id"] == str(assignee.user_id)
    assert assigned.json()["group"]["member_count"] == 2
    assert _case(second).assignee_staff_id == assignee.user_id
    assert_error_response(invalid, status=422, error_code="ADMIN_REPORT_ASSIGNEE_INVALID")
    assert forbidden.status_code == 403


def test_a_police_report_is_recorded_and_shown_on_the_case(
    integration_client: TestClient,
) -> None:
    case_id = seed_case(reporter_user_id=uuid4(), status="closed")
    reported = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=2)
    headers = _headers(integration_client, Staff("moderator"))

    recorded = integration_client.post(
        f"{CASES}/{case_id}/police-reports",
        json={
            "police_report_ref": "KUI-2026-17",
            "reported_at": reported.isoformat(),
            "note": None,
        },
        headers=headers,
    )
    missing = integration_client.post(
        f"{CASES}/{uuid4()}/police-reports",
        json={
            "police_report_ref": "KUI-2026-18",
            "reported_at": reported.isoformat(),
            "note": None,
        },
        headers=headers,
    )
    detail = integration_client.get(f"{CASES}/{case_id}", headers=headers)

    assert recorded.status_code == 201, recorded.text
    assert recorded.json()["recorded_by"]["role"] == "moderator"
    assert_error_response(missing, status=404, error_code="REPORT_CASE_NOT_FOUND")
    assert [report["police_report_ref"] for report in detail.json()["police_reports"]] == [
        "KUI-2026-17"
    ]
    assert _audit_actions(case_id) == ["reports.case.record_police_report"]


def test_assignable_staff_lists_the_enabled_moderators_admins_and_super_admins(
    integration_client: TestClient, integration_settings: Any
) -> None:
    moderator, admin, super_admin = Staff("moderator"), Staff("admin"), Staff("super_admin")
    support, disabled = Staff("support"), Staff("moderator")
    disabled.update_credentials(disabled_at=datetime.now(UTC))
    plain_user = create_authenticated_user(integration_client, integration_settings).id
    url = "/v1/admin/reports/assignable-staff"

    responses = {
        staff.role: integration_client.get(url, headers=_headers(integration_client, staff))
        for staff in (moderator, admin, super_admin)
    }
    forbidden = integration_client.get(url, headers=_headers(integration_client, support))
    unauthenticated = integration_client.get(url)

    for response in responses.values():
        assert response.status_code == 200, response.text
    items = responses["moderator"].json()["items"]
    by_id = {item["staff_id"]: item for item in items}
    assert by_id[str(moderator.user_id)]["role"] == "moderator"
    assert by_id[str(admin.user_id)]["role"] == "admin"
    assert by_id[str(super_admin.user_id)] == {
        "staff_id": str(super_admin.user_id),
        "display_name": "Anna Admin",
        "role": "super_admin",
    }
    assert str(support.user_id) not in by_id
    assert str(disabled.user_id) not in by_id
    assert str(plain_user) not in by_id
    assert [item["display_name"].casefold() for item in items] == sorted(
        item["display_name"].casefold() for item in items
    )
    assert forbidden.status_code == 403
    assert unauthenticated.status_code == 401


def test_a_disabled_staff_member_is_not_accepted_as_assignee(
    integration_client: TestClient,
) -> None:
    case_id = seed_case(reporter_user_id=uuid4())
    disabled = Staff("moderator")
    disabled.update_credentials(disabled_at=datetime.now(UTC))
    headers = _headers(integration_client, Staff("admin"))

    response = integration_client.put(
        f"{CASES}/{case_id}/assignee",
        json={"assignee_staff_id": str(disabled.user_id)},
        headers=headers,
    )

    assert_error_response(response, status=422, error_code="ADMIN_REPORT_ASSIGNEE_INVALID")
