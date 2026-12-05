"""`GET /v1/admin/notifications/staff-alerts` and `POST .../{alert_id}/read` through the real app,
the migrated tables and the real audits service (story 20-13; notifications.admin.yaml; BRQ-13 A2,
A13, A14, A17, AC3, AC13, R6, R11)."""

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationStaffAlertModel,
    NotificationStaffAlertReadModel,
)
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    auth_headers,
    create_authenticated_user,
    run_db_operation,
)

pytestmark = pytest.mark.integration

ALERTS = "/v1/admin/notifications/staff-alerts"
BASE = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


@pytest.fixture
def client(integration_client: TestClient) -> Generator[TestClient]:
    yield integration_client


def _sign_in(client: TestClient, member: Staff, language: str = "en") -> dict[str, str]:
    response = member.sign_in(client)
    assert response.status_code == 200, response.text
    return {**auth_headers(response.json()["access_token"]), "Accept-Language": language}


def _seed_alert(
    alert_type: str = "age_review_queued",
    *,
    roles: tuple[str, ...] = ("moderator",),
    recipient: UUID | None = None,
    minutes: int = 0,
    object_type: str | None = "case",
    params: dict[str, str] | None = None,
) -> UUID:
    alert_id = uuid4()

    async def operation(session: Any) -> None:
        session.add(
            NotificationStaffAlertModel(
                id=alert_id,
                alert_type=alert_type,
                roles=list(roles),
                recipient_user_id=recipient,
                object_type=object_type,
                object_id=uuid4(),
                params=params or {},
                created_at=BASE + timedelta(minutes=minutes),
            )
        )
        await session.commit()

    run_db_operation(operation)
    return alert_id


def _mark_read_in_db(alert_id: UUID, user_id: UUID) -> None:
    async def operation(session: Any) -> None:
        session.add(NotificationStaffAlertReadModel(alert_id=alert_id, user_id=user_id))
        await session.commit()

    run_db_operation(operation)


def _audit_actions(alert_id: UUID) -> list[AuditActionEntryModel]:
    async def read(session: Any) -> list[AuditActionEntryModel]:
        statement = select(AuditActionEntryModel).where(AuditActionEntryModel.object_id == alert_id)
        return list((await session.execute(statement)).scalars())

    return run_db_operation(read)


def _read_rows(alert_id: UUID) -> list[tuple[UUID, datetime]]:
    async def read(session: Any) -> list[tuple[UUID, datetime]]:
        statement = select(
            NotificationStaffAlertReadModel.user_id, NotificationStaffAlertReadModel.read_at
        ).where(NotificationStaffAlertReadModel.alert_id == alert_id)
        return [(row.user_id, row.read_at) for row in await session.execute(statement)]

    return run_db_operation(read)


def _ids(response: Any) -> list[str]:
    assert response.status_code == 200, response.text
    return [item["alert_id"] for item in response.json()["items"]]


def test_each_member_sees_alerts_of_their_role_or_to_them_newest_first(
    client: TestClient,
) -> None:
    moderator, other_moderator, admin = Staff("moderator"), Staff("moderator"), Staff("admin")
    to_role = _seed_alert(minutes=1)
    to_me = _seed_alert(
        "staff_account_locked",
        roles=("admin",),
        recipient=moderator.user_id,
        minutes=3,
        object_type="staff_account",
        params={"locked_until": "2026-12-01T10:00:00+00:00"},
    )
    _seed_alert(roles=("moderator",), recipient=other_moderator.user_id, minutes=2)
    to_admins = _seed_alert(
        "incident_registered",
        roles=("super_admin", "admin"),
        object_type="incident",
        params={"incident_number": "I-7"},
    )

    mine = client.get(ALERTS, headers=_sign_in(client, moderator))
    admins = client.get(ALERTS, headers=_sign_in(client, admin, "ru"))

    assert_matches_contract_schema(mine.json(), "AdminStaffAlertPageResponse")
    assert _ids(mine) == [str(to_me), str(to_role)]
    assert mine.json()["unread_count"] == 2
    assert mine.json()["pagination"]["total_items"] == 2
    first = mine.json()["items"][0]
    assert first["alert_type"] == "staff_account_locked"
    assert first["title"] == "Staff account locked"
    assert first["object_type"] == "staff_account"
    assert first["read_at"] is None
    assert _ids(admins) == [str(to_admins)]
    assert "I-7" in admins.json()["items"][0]["body"]
    assert admins.json()["items"][0]["title"] == "Зарегистрирован инцидент"


def test_unread_only_and_alert_type_filter_the_page_and_the_badge_counts_all_unread(
    client: TestClient,
) -> None:
    member = Staff("support")
    read = _seed_alert("audit_chain_mismatch", roles=("support",), minutes=1)
    unread = _seed_alert("audit_chain_mismatch", roles=("support",), minutes=2)
    other = _seed_alert("emergency_admin_activity", roles=("support",), minutes=3)
    _mark_read_in_db(read, member.user_id)
    headers = _sign_in(client, member)

    unread_page = client.get(ALERTS, headers=headers, params={"unread_only": "true"})
    typed = client.get(ALERTS, headers=headers, params={"alert_type": "audit_chain_mismatch"})

    assert _ids(unread_page) == [str(other), str(unread)]
    assert unread_page.json()["unread_count"] == 2
    assert _ids(typed) == [str(unread), str(read)]
    assert typed.json()["items"][1]["read_at"] is not None
    assert typed.json()["unread_count"] == 2


def test_rows_of_a_type_outside_the_contract_enum_are_never_listed(client: TestClient) -> None:
    member = Staff("moderator")
    listed = _seed_alert()

    async def operation(session: Any) -> None:
        await session.execute(
            text(
                "INSERT INTO notification_staff_alerts (id, alert_type, roles, params) "
                "VALUES (:id, 'retired_type', ARRAY['moderator']::varchar(16)[], '{}'::jsonb)"
            ),
            {"id": uuid4()},
        )
        await session.commit()

    run_db_operation(operation)

    response = client.get(ALERTS, headers=_sign_in(client, member))

    assert _ids(response) == [str(listed)]
    assert response.json()["unread_count"] == 1


def test_ascending_order_and_pages(client: TestClient) -> None:
    member = Staff("admin")
    alerts = [_seed_alert(roles=("admin",), minutes=minute) for minute in range(3)]

    response = client.get(
        ALERTS,
        headers=_sign_in(client, member),
        params={"sorting_method": "asc", "limit": 2, "page_number": 2},
    )

    assert _ids(response) == [str(alerts[2])]
    assert response.json()["pagination"]["total_items"] == 3


def test_an_unknown_sort_key_and_alert_type_are_refused(client: TestClient) -> None:
    headers = _sign_in(client, Staff("support"))

    sort = client.get(ALERTS, headers=headers, params={"sort_key": "alert_type"})
    alert_type = client.get(ALERTS, headers=headers, params={"alert_type": "retired_type"})

    assert_error_response(sort, status=422, error_code="INVALID_SORT_KEY")
    assert_error_response(alert_type, status=422, error_code="VALIDATION_FAILED")


def test_marking_read_is_per_member_idempotent_and_audited_once(client: TestClient) -> None:
    moderator, other = Staff("moderator"), Staff("moderator")
    alert_id = _seed_alert()
    headers = _sign_in(client, moderator)

    first = client.post(f"{ALERTS}/{alert_id}/read", headers=headers)
    again = client.post(f"{ALERTS}/{alert_id}/read", headers=headers)
    other_view = client.get(ALERTS, headers=_sign_in(client, other))

    assert first.status_code == 200, first.text
    assert_matches_contract_schema(first.json(), "AdminStaffAlert")
    assert first.json()["alert_id"] == str(alert_id)
    assert first.json()["read_at"] is not None
    assert again.status_code == 200, again.text
    assert again.json()["read_at"] == first.json()["read_at"]
    assert [user_id for user_id, _ in _read_rows(alert_id)] == [moderator.user_id]
    [entry] = _audit_actions(alert_id)
    assert (entry.action, entry.module, entry.object_type) == (
        "notifications.staff_alert.mark_read",
        "notifications",
        "staff_alert",
    )
    assert (entry.actor_id, entry.actor_role) == (moderator.user_id, "moderator")
    assert entry.details == {"alert_type": "age_review_queued"}
    assert other_view.json()["items"][0]["read_at"] is None
    assert other_view.json()["unread_count"] == 1
    mine = client.get(ALERTS, headers=headers)
    assert mine.json()["unread_count"] == 0


@pytest.mark.parametrize("case", ["unknown", "other_role", "other_member", "unlisted_type"])
def test_an_alert_not_addressed_to_the_member_is_not_found(client: TestClient, case: str) -> None:
    member = Staff("support")
    alert_id: UUID
    if case == "unknown":
        alert_id = uuid4()
    elif case == "other_role":
        alert_id = _seed_alert(roles=("moderator",))
    elif case == "other_member":
        alert_id = _seed_alert(roles=("support",), recipient=uuid4())
    else:
        alert_id = uuid4()

        async def operation(session: Any) -> None:
            await session.execute(
                text(
                    "INSERT INTO notification_staff_alerts (id, alert_type, roles, params) "
                    "VALUES (:id, 'retired_type', ARRAY['support']::varchar(16)[], '{}'::jsonb)"
                ),
                {"id": alert_id},
            )
            await session.commit()

        run_db_operation(operation)

    response = client.post(f"{ALERTS}/{alert_id}/read", headers=_sign_in(client, member))

    assert_error_response(response, status=404, error_code="ADMIN_STAFF_ALERT_NOT_FOUND")
    assert _read_rows(alert_id) == []
    assert _audit_actions(alert_id) == []


def test_an_alert_named_to_the_member_is_theirs_whatever_its_roles(client: TestClient) -> None:
    member = Staff("support")
    alert_id = _seed_alert(roles=("super_admin",), recipient=member.user_id)
    headers = _sign_in(client, member)

    listed = client.get(ALERTS, headers=headers)
    marked = client.post(f"{ALERTS}/{alert_id}/read", headers=headers)

    assert _ids(listed) == [str(alert_id)]
    assert marked.status_code == 200, marked.text


@pytest.mark.parametrize("role", ["super_admin", "admin", "moderator", "support"])
def test_every_staff_role_may_list_and_mark(client: TestClient, role: str) -> None:
    member = Staff(role)
    alert_id = _seed_alert(roles=(role,))
    headers = _sign_in(client, member)

    listed = client.get(ALERTS, headers=headers)
    marked = client.post(f"{ALERTS}/{alert_id}/read", headers=headers)

    assert _ids(listed) == [str(alert_id)]
    assert marked.status_code == 200, marked.text


def test_no_token_is_401_and_an_app_user_token_is_forbidden(
    client: TestClient, integration_settings: Any
) -> None:
    user = create_authenticated_user(client, integration_settings)

    anonymous = client.get(ALERTS)
    app_user = client.post(f"{ALERTS}/{uuid4()}/read", headers=auth_headers(user.access_token))

    assert anonymous.status_code == 401
    assert_error_response(app_user, status=403, error_code="FORBIDDEN")
