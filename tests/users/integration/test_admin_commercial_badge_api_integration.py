"""The moderator Commercial badge against the stack (admin foundation story 13-7; BRQ-02 S7,
A11, R9; BRQ-13 R6). The audit port is the real audits service."""

from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.outbox.models import OutboxEventModel
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    SEED_CITY_ID,
    auth_headers,
    create_authenticated_user,
    run_db_operation,
)

pytestmark = pytest.mark.integration

REASON = "Sells tickets as a business"


def _headers(client: TestClient, role: str) -> tuple[Staff, dict[str, str]]:
    staff = Staff(role)
    response = staff.sign_in(client)
    assert response.status_code == 200
    return staff, auth_headers(response.json()["access_token"])


def _person(**values: Any) -> UUID:
    user_id = uuid4()

    async def command(session: Any) -> None:
        session.add(
            UserModel(
                id=user_id,
                role="user",
                status="active",
                display_name="Aigerim",
                date_of_birth=date(1995, 4, 2),
                city_id=SEED_CITY_ID,
                authorization_version=1,
                created_at=datetime.now(UTC),
                **values,
            )
        )
        await session.commit()

    run_db_operation(command)
    return user_id


def _stored(user_id: UUID) -> UserModel:
    async def read(session: Any) -> UserModel:
        return (
            await session.execute(
                select(UserModel)
                .where(UserModel.id == user_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()

    return run_db_operation(read)


def _changes(user_id: UUID) -> list[dict[str, Any]]:
    async def read(session: Any) -> list[dict[str, Any]]:
        result = await session.execute(
            select(OutboxEventModel.payload).where(
                OutboxEventModel.name == "users.user.commercial_changed"
            )
        )
        return [dict(p) for p in result.scalars() if p["user_id"] == str(user_id)]

    return run_db_operation(read)


def _audits() -> list[AuditActionEntryModel]:
    async def read(session: Any) -> list[AuditActionEntryModel]:
        result = await session.execute(
            select(AuditActionEntryModel).where(
                AuditActionEntryModel.action == "users.commercial_badge.set"
            )
        )
        return list(result.scalars())

    return run_db_operation(read)


def _put(client: TestClient, headers: dict[str, str], user_id: UUID, is_commercial: bool) -> Any:
    return client.put(
        f"/v1/admin/users/{user_id}/commercial-badge",
        headers=headers,
        json={"is_commercial": is_commercial, "reason": REASON},
    )


@pytest.mark.parametrize("role", ["moderator", "admin", "super_admin"])
def test_a_moderator_sets_the_badge_with_the_moderator_as_the_setter(
    integration_client: TestClient, role: str
) -> None:
    person = _person()
    staff, headers = _headers(integration_client, role)

    response = _put(integration_client, headers, person, True)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminUserCommercialBadgeResponse")
    assert (body["is_commercial"], body["commercial_set_by"]) == (True, "moderator")
    assert body["commercial_set_at"] is not None
    stored = _stored(person)
    assert (stored.is_commercial, stored.commercial_set_by) == (True, "moderator")
    [event] = _changes(person)
    assert (event["is_commercial"], event["set_by"]) == (True, "moderator")
    [entry] = _audits()
    assert (entry.actor_id, entry.object_id, entry.reason) == (staff.user_id, person, REASON)


def test_clearing_the_badge_leaves_no_setter(integration_client: TestClient) -> None:
    person = _person(
        is_commercial=True, commercial_set_by="user", commercial_set_at=datetime.now(UTC)
    )
    _, headers = _headers(integration_client, "moderator")

    response = _put(integration_client, headers, person, False)

    assert response.json() == {
        "user_id": str(person),
        "is_commercial": False,
        "commercial_set_by": None,
        "commercial_set_at": None,
    }
    stored = _stored(person)
    assert (stored.is_commercial, stored.commercial_set_by, stored.commercial_set_at) == (
        False,
        None,
        None,
    )
    assert [event["is_commercial"] for event in _changes(person)] == [False]


def test_the_user_cannot_turn_a_moderator_badge_off_but_a_moderator_can(
    integration_client: TestClient, integration_settings: Any
) -> None:
    owner = create_authenticated_user(integration_client, integration_settings)
    _, headers = _headers(integration_client, "moderator")
    assert _put(integration_client, headers, owner.id, True).status_code == 200

    refused = integration_client.put(
        "/v1/users/me/commercial",
        headers=auth_headers(owner.access_token),
        json={"is_commercial": False},
    )
    cleared = _put(integration_client, headers, owner.id, False)

    assert_error_response(refused, status=409, error_code="COMMERCIAL_SET_BY_MODERATOR")
    assert cleared.status_code == 200
    assert _stored(owner.id).is_commercial is False


def test_a_request_that_changes_nothing_writes_nothing(integration_client: TestClient) -> None:
    person = _person(
        is_commercial=True, commercial_set_by="moderator", commercial_set_at=datetime.now(UTC)
    )
    _, headers = _headers(integration_client, "moderator")

    response = _put(integration_client, headers, person, True)

    assert response.status_code == 200
    assert response.json()["commercial_set_by"] == "moderator"
    assert _changes(person) == []
    assert _audits() == []


def test_support_cannot_set_the_badge(integration_client: TestClient) -> None:
    person = _person()
    _, headers = _headers(integration_client, "support")

    response = _put(integration_client, headers, person, True)

    assert_error_response(response, status=403, error_code="FORBIDDEN")
    assert _stored(person).is_commercial is False


def test_an_unknown_user_and_a_staff_row_have_no_badge(integration_client: TestClient) -> None:
    staff, headers = _headers(integration_client, "admin")

    unknown = _put(integration_client, headers, uuid4(), True)
    staff_row = _put(integration_client, headers, staff.user_id, True)

    assert_error_response(unknown, status=404, error_code="USER_NOT_FOUND")
    assert_error_response(staff_row, status=404, error_code="USER_NOT_FOUND")


def test_the_reason_is_required(integration_client: TestClient) -> None:
    person = _person()
    _, headers = _headers(integration_client, "moderator")

    response = integration_client.put(
        f"/v1/admin/users/{person}/commercial-badge",
        headers=headers,
        json={"is_commercial": True, "reason": "no"},
    )

    assert response.status_code == 422
    assert _stored(person).is_commercial is False
