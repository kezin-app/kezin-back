"""The admin audit reads over HTTP, PostgreSQL and the real staff token (audits stories 9.5, 9.6)."""

from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.common.contracts.audit import AuditActionInput, AuditActor
from app.core.dependencies import build_audit_service, build_event_registry
from tests.auth.staff_harness import Staff
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, run_db_operation

pytestmark = pytest.mark.integration

ACTIONS = "/v1/admin/audits/actions"
ACCESS = "/v1/admin/audits/access"


def _headers(client: TestClient, staff: Staff) -> dict[str, str]:
    response = staff.sign_in(client)
    assert response.status_code == 200
    return auth_headers(response.json()["access_token"])


def _record_action(actor: Staff, **fields: object) -> UUID:
    values: dict[str, object] = {
        "actor": AuditActor("staff", actor.user_id, actor.role, uuid4(), False),
        "action": "users.user.suspend",
        "module": "users",
        "object_type": "user",
        "object_id": uuid4(),
    }
    values.update(fields)

    async def command(session):  # type: ignore[no-untyped-def]
        entry_id = await build_audit_service(build_event_registry()).record_action(
            session,
            AuditActionInput(**values),  # type: ignore[arg-type]
        )
        await session.commit()
        return entry_id

    return run_db_operation(command)


def _access_count(actor: Staff, kind: str) -> int:
    async def query(session):  # type: ignore[no-untyped-def]
        result = await session.execute(
            text(
                "SELECT count(*) FROM audit_access_entries "
                "WHERE actor_id = :actor AND access_kind = :kind"
            ),
            {"actor": actor.user_id, "kind": kind},
        )
        return int(result.scalar_one())

    return run_db_operation(query)


def test_action_log_filters_by_actor_and_module_and_shows_actor_and_hash(
    integration_client: TestClient,
) -> None:
    moderator = Staff("moderator")
    other = Staff("admin")
    object_id = uuid4()
    mine = _record_action(moderator, object_id=object_id, module="reports", action="reports.x.y")
    _record_action(other)

    response = integration_client.get(
        ACTIONS,
        params={"actor_id": str(moderator.user_id), "module": "reports"},
        headers=_headers(integration_client, moderator),
    )

    assert response.status_code == 200
    body = response.json()
    assert [item["entry_id"] for item in body["items"]] == [str(mine)]
    item = body["items"][0]
    assert item["actor"]["role"] == "moderator"
    assert item["actor"]["display_name"] == moderator.display_name
    assert len(item["entry_hash"]) == 64
    assert body["pagination"]["total_items"] == 1


def test_one_action_entry_and_an_unknown_id(integration_client: TestClient) -> None:
    admin = Staff("admin")
    entry_id = _record_action(admin)
    headers = _headers(integration_client, admin)

    found = integration_client.get(f"{ACTIONS}/{entry_id}", headers=headers)
    missing = integration_client.get(f"{ACTIONS}/{uuid4()}", headers=headers)

    assert found.status_code == 200
    assert found.json()["entry_id"] == str(entry_id)
    assert_error_response(missing, status=404, error_code="AUDIT_ENTRY_NOT_FOUND")


def test_a_sort_key_other_than_occurred_at_is_refused(integration_client: TestClient) -> None:
    admin = Staff("admin")
    headers = _headers(integration_client, admin)

    for path in (ACTIONS, ACCESS):
        response = integration_client.get(path, params={"sort_key": "reason"}, headers=headers)
        assert_error_response(response, status=422, error_code="INVALID_SORT_KEY")


def test_support_gets_403_on_both_logs_and_moderator_only_on_the_access_log(
    integration_client: TestClient,
) -> None:
    support = _headers(integration_client, Staff("support"))
    moderator = _headers(integration_client, Staff("moderator"))

    assert_error_response(
        integration_client.get(ACTIONS, headers=support), status=403, error_code="FORBIDDEN"
    )
    assert_error_response(
        integration_client.get(ACCESS, headers=support), status=403, error_code="FORBIDDEN"
    )
    assert_error_response(
        integration_client.get(ACCESS, headers=moderator), status=403, error_code="FORBIDDEN"
    )
    assert integration_client.get(ACTIONS, headers=moderator).status_code == 200


def test_reading_the_access_log_is_itself_logged(integration_client: TestClient) -> None:
    admin = Staff("admin")
    headers = _headers(integration_client, admin)

    first = integration_client.get(ACCESS, headers=headers)
    second = integration_client.get(
        ACCESS,
        params={"access_kind": "access_log_view", "actor_id": str(admin.user_id)},
        headers=headers,
    )

    assert first.status_code == 200
    assert second.status_code == 200
    # The first read is visible to the second; the second wrote its own entry before reading.
    assert second.json()["items"][0]["access_kind"] == "access_log_view"
    assert second.json()["items"][0]["actor"]["user_id"] == str(admin.user_id)
    assert _access_count(admin, "access_log_view") == 2


def test_no_write_route_exists_under_admin_audits(integration_client: TestClient) -> None:
    paths = integration_client.get("/openapi.json").json()["paths"]
    audit_paths = {path: item for path, item in paths.items() if "/admin/audits" in path}

    assert len(audit_paths) == 3
    assert {method for item in audit_paths.values() for method in item} == {"get"}
