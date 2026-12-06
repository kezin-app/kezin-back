"""Staff account management against the stack (admin foundation story 13-10; BRQ-13 4.2, 4.3,
A16, A17, R6, R11). The credentials, sessions and audit ports are the real auth and audits
services; only the setup link base is fixed by an override."""

from collections.abc import Generator
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.common.admin.setup_link import SetupLinkBuilder
from app.core.dependencies import get_setup_link_builder
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.auth.staff_harness import PASSWORD, Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, create_authenticated_user, run_db_operation

pytestmark = pytest.mark.integration

ACCOUNTS = "/v1/admin/staff-accounts"
SETUP = "/v1/admin/auth/password-setup"
ME = "/v1/admin/auth/me"
REASON = "Agreed in the team meeting"
NEW_PASSWORD = "synthetic-new-password-9"


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    app: Any = integration_client.app
    app.dependency_overrides[get_setup_link_builder] = lambda: SetupLinkBuilder(
        "https://admin.example.test"
    )
    yield integration_client
    app.dependency_overrides.pop(get_setup_link_builder, None)


def _headers(client: TestClient, staff: Staff) -> dict[str, str]:
    response = staff.sign_in(client)
    assert response.status_code == 200, response.text
    return auth_headers(response.json()["access_token"])


def _token_of(setup_url: str) -> str:
    return parse_qs(urlparse(urlparse(setup_url).fragment).query)["token"][0]


def _user(user_id: UUID) -> UserModel:
    async def read(session: Any) -> UserModel:
        return (
            await session.execute(
                select(UserModel)
                .where(UserModel.id == user_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()

    return run_db_operation(read)


def _audits(action: str) -> list[AuditActionEntryModel]:
    async def read(session: Any) -> list[AuditActionEntryModel]:
        result = await session.execute(
            select(AuditActionEntryModel).where(AuditActionEntryModel.action == action)
        )
        return list(result.scalars())

    return run_db_operation(read)


def _post(client: TestClient, headers: dict[str, str], user_id: UUID, action: str) -> Any:
    return client.post(f"{ACCOUNTS}/{user_id}/{action}", headers=headers, json={"reason": REASON})


def _create(client: TestClient, headers: dict[str, str], **values: Any) -> Any:
    body = {
        "email": f"new-{uuid4().hex[:8]}@example.com",
        "display_name": "Mira Staff",
        "role": "moderator",
        "is_emergency": False,
        **values,
    }
    return client.post(ACCOUNTS, headers=headers, json=body)


# --- list -------------------------------------------------------------------------------------


def test_the_list_matches_the_contract_with_the_account_state(client: TestClient) -> None:
    actor = Staff("super_admin")
    locked = Staff("support", failed_attempts=0)
    invited = Staff("moderator", password_hash=None)
    headers = _headers(client, actor)

    response = client.get(ACCOUNTS, headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminStaffAccountPageResponse")
    states = {item["user_id"]: item["account_state"] for item in body["items"]}
    assert states[str(actor.user_id)] == "active"
    assert states[str(locked.user_id)] == "active"
    assert states[str(invited.user_id)] == "invited"
    assert body["pagination"]["total_items"] == 3
    me = next(item for item in body["items"] if item["user_id"] == str(actor.user_id))
    assert (me["email"], me["role"], me["last_sign_in_at"] is not None) == (
        actor.email,
        "super_admin",
        True,
    )


def test_the_list_sorts_pages_and_refuses_another_key(client: TestClient) -> None:
    actor = Staff("super_admin")
    Staff("admin")
    Staff("support")
    headers = _headers(client, actor)

    by_role = client.get(
        ACCOUNTS, headers=headers, params={"sort_key": "role", "sorting_method": "asc"}
    )
    paged = client.get(ACCOUNTS, headers=headers, params={"limit": 2, "page_number": 2})
    refused = client.get(ACCOUNTS, headers=headers, params={"sort_key": "email"})

    assert [item["role"] for item in by_role.json()["items"]] == ["admin", "super_admin", "support"]
    assert (len(paged.json()["items"]), paged.json()["pagination"]["total_pages"]) == (1, 2)
    assert_error_response(refused, status=422, error_code="INVALID_SORT_KEY")


@pytest.mark.parametrize("role", ["admin", "moderator", "support"])
def test_every_operation_is_for_a_super_admin_only(client: TestClient, role: str) -> None:
    headers = _headers(client, Staff(role))
    target = uuid4()
    calls = [
        client.get(ACCOUNTS, headers=headers),
        _create(client, headers),
        client.put(
            f"{ACCOUNTS}/{target}/role", headers=headers, json={"role": "admin", "reason": REASON}
        ),
        _post(client, headers, target, "disable"),
        _post(client, headers, target, "enable"),
        _post(client, headers, target, "setup-link"),
        _post(client, headers, target, "session-revocation"),
    ]

    for response in calls:
        assert_error_response(response, status=403, error_code="FORBIDDEN")


# --- create -----------------------------------------------------------------------------------


def test_a_created_account_is_invited_and_its_link_sets_the_password(client: TestClient) -> None:
    actor = Staff("super_admin")
    headers = _headers(client, actor)

    response = _create(client, headers, email="Mira.Staff@Example.com")

    assert response.status_code == 201, response.text
    body = response.json()
    assert_matches_contract_schema(body["account"], "AdminStaffAccount")
    assert_matches_contract_schema(body["setup"], "AdminStaffSetupLinkResponse")
    assert (body["account"]["account_state"], body["account"]["email"]) == (
        "invited",
        "mira.staff@example.com",
    )
    assert body["setup"]["setup_url"].startswith(
        "https://admin.example.test/#/sign-in/password-setup?token="
    )
    stored = _user(UUID(body["account"]["user_id"]))
    assert (stored.role, stored.status, stored.display_name) == (
        "moderator",
        "active",
        "Mira Staff",
    )
    assert stored.date_of_birth is None and stored.city_id is None
    token = _token_of(body["setup"]["setup_url"])
    setup = client.post(SETUP, json={"setup_token": token, "password": NEW_PASSWORD})
    assert setup.status_code == 200, setup.text
    signed_in = client.post(
        "/v1/admin/auth/sign-in",
        json={"email": "mira.staff@example.com", "password": NEW_PASSWORD},
    )
    assert signed_in.status_code == 200
    [entry] = _audits("users.staff_account.created")
    assert (entry.actor_id, entry.object_id) == (actor.user_id, stored.id)
    assert token not in str(entry.details) and "example.com" not in str(entry.details)


def test_the_emergency_account_is_a_super_admin(client: TestClient) -> None:
    headers = _headers(client, Staff("super_admin"))

    emergency = _create(client, headers, role="super_admin", is_emergency=True)
    refused = _create(client, headers, role="admin", is_emergency=True)

    assert emergency.status_code == 201
    assert emergency.json()["account"]["is_emergency"] is True
    assert_error_response(refused, status=422, error_code="ADMIN_STAFF_EMERGENCY_ROLE_INVALID")


def test_a_used_email_is_a_conflict_and_leaves_no_users_row(client: TestClient) -> None:
    actor = Staff("super_admin")
    headers = _headers(client, actor)
    first = _create(client, headers, email="same@example.com")

    again = _create(client, headers, email="SAME@example.com")

    assert first.status_code == 201
    assert_error_response(again, status=409, error_code="ADMIN_STAFF_EMAIL_TAKEN")

    async def count(session: Any) -> int:
        result = await session.execute(select(UserModel).where(UserModel.role == "moderator"))
        return len(result.scalars().all())

    assert run_db_operation(count) == 1


def test_the_create_request_is_validated(client: TestClient) -> None:
    headers = _headers(client, Staff("super_admin"))

    for body in (
        {"email": "not-an-email", "display_name": "Mira", "role": "admin", "is_emergency": False},
        {"email": "a@example.com", "display_name": "M", "role": "admin", "is_emergency": False},
        {"email": "a@example.com", "display_name": "Mira", "role": "user", "is_emergency": False},
        {"email": "a@example.com", "display_name": "Mira", "role": "admin"},
    ):
        assert client.post(ACCOUNTS, headers=headers, json=body).status_code == 422


# --- role -------------------------------------------------------------------------------------


def test_a_role_change_bumps_the_version_and_ends_the_old_token(client: TestClient) -> None:
    actor = Staff("super_admin")
    target = Staff("support")
    headers = _headers(client, actor)
    target_headers = _headers(client, target)
    assert client.get(ME, headers=target_headers).status_code == 200

    response = client.put(
        f"{ACCOUNTS}/{target.user_id}/role",
        headers=headers,
        json={"role": "moderator", "reason": REASON},
    )

    assert response.status_code == 200, response.text
    assert_matches_contract_schema(response.json(), "AdminStaffAccount")
    assert response.json()["role"] == "moderator"
    stored = _user(target.user_id)
    assert (stored.role, stored.authorization_version) == ("moderator", 2)
    assert client.get(ME, headers=target_headers).status_code in (401, 403)
    [entry] = _audits("users.staff_account.role_changed")
    assert (entry.object_id, entry.reason, entry.details) == (
        target.user_id,
        REASON,
        {"from": "support", "to": "moderator"},
    )


def test_a_role_change_to_the_same_role_writes_nothing(client: TestClient) -> None:
    target = Staff("support")
    headers = _headers(client, Staff("super_admin"))

    response = client.put(
        f"{ACCOUNTS}/{target.user_id}/role",
        headers=headers,
        json={"role": "support", "reason": REASON},
    )

    assert response.status_code == 200
    assert _user(target.user_id).authorization_version == 1
    assert _audits("users.staff_account.role_changed") == []


def test_nobody_changes_their_own_role_or_disables_themselves(client: TestClient) -> None:
    actor = Staff("super_admin")
    Staff("super_admin")
    headers = _headers(client, actor)

    role = client.put(
        f"{ACCOUNTS}/{actor.user_id}/role",
        headers=headers,
        json={"role": "admin", "reason": REASON},
    )
    disable = _post(client, headers, actor.user_id, "disable")

    assert_error_response(role, status=409, error_code="ADMIN_STAFF_SELF_CHANGE_FORBIDDEN")
    assert_error_response(disable, status=409, error_code="ADMIN_STAFF_SELF_CHANGE_FORBIDDEN")


def test_an_invited_super_admin_is_changed_freely_while_another_is_active(
    client: TestClient,
) -> None:
    actor = Staff("super_admin")
    other = Staff("super_admin", password_hash=None)  # invited: cannot sign in, does not count
    headers = _headers(client, actor)

    demote = client.put(
        f"{ACCOUNTS}/{other.user_id}/role",
        headers=headers,
        json={"role": "admin", "reason": REASON},
    )
    disable = _post(client, headers, other.user_id, "disable")

    # `other` has no password yet, so it is no active super admin and its change leaves the actor.
    assert demote.status_code == 200
    assert disable.status_code == 200
    assert _user(other.user_id).role == "admin"


def test_a_super_admin_cannot_be_demoted_by_another_when_they_are_the_last_active_one(
    client: TestClient,
) -> None:
    actor = Staff("super_admin")
    victim = Staff("super_admin")
    headers = _headers(client, actor)
    # The actor stops being able to sign in elsewhere: only `victim` stays active for the check.
    actor_credentials = actor.credentials()
    assert actor_credentials is not None
    actor.update_credentials(disabled_at=actor_credentials.created_at)

    demote = client.put(
        f"{ACCOUNTS}/{victim.user_id}/role",
        headers=headers,
        json={"role": "admin", "reason": REASON},
    )
    disable = _post(client, headers, victim.user_id, "disable")

    assert_error_response(demote, status=409, error_code="ADMIN_STAFF_LAST_SUPER_ADMIN")
    assert_error_response(disable, status=409, error_code="ADMIN_STAFF_LAST_SUPER_ADMIN")
    assert _user(victim.user_id).role == "super_admin"


# --- disable, enable, sessions, setup link -----------------------------------------------------


def test_disable_blocks_sign_in_and_ends_sessions_and_enable_restores_it(
    client: TestClient,
) -> None:
    actor = Staff("super_admin")
    target = Staff("moderator")
    headers = _headers(client, actor)
    target_headers = _headers(client, target)

    disabled = _post(client, headers, target.user_id, "disable")

    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["account_state"] == "disabled"
    assert client.get(ME, headers=target_headers).status_code == 401
    assert_error_response(target.sign_in(client), status=403, error_code="STAFF_ACCOUNT_DISABLED")

    enabled = _post(client, headers, target.user_id, "enable")

    assert enabled.status_code == 200
    assert enabled.json()["account_state"] == "active"
    assert target.sign_in(client).status_code == 200
    assert [e.action for e in _audits("users.staff_account.disabled")] == [
        "users.staff_account.disabled"
    ]
    assert len(_audits("users.staff_account.enabled")) == 1


def test_a_revocation_signs_the_member_out_everywhere_and_counts_the_sessions(
    client: TestClient,
) -> None:
    actor = Staff("super_admin")
    target = Staff("admin")
    headers = _headers(client, actor)
    first, second = _headers(client, target), _headers(client, target)

    response = _post(client, headers, target.user_id, "session-revocation")

    assert response.status_code == 200, response.text
    assert_matches_contract_schema(response.json(), "AdminStaffSessionRevocationResponse")
    assert response.json() == {"revoked_sessions": 2}
    assert client.get(ME, headers=first).status_code == 401
    assert client.get(ME, headers=second).status_code == 401
    assert client.get(ME, headers=headers).status_code == 200
    assert _post(client, headers, target.user_id, "session-revocation").json() == {
        "revoked_sessions": 0
    }


def test_a_reissued_link_voids_the_password_and_sets_a_new_one_once(client: TestClient) -> None:
    actor = Staff("super_admin")
    target = Staff("moderator")
    headers = _headers(client, actor)
    target_headers = _headers(client, target)

    response = _post(client, headers, target.user_id, "setup-link")

    assert response.status_code == 200, response.text
    assert_matches_contract_schema(response.json(), "AdminStaffSetupLinkResponse")
    token = _token_of(response.json()["setup_url"])
    assert client.get(ME, headers=target_headers).status_code == 401
    assert target.sign_in(client, PASSWORD).status_code == 401
    setup = client.post(SETUP, json={"setup_token": token, "password": NEW_PASSWORD})
    assert setup.status_code == 200, setup.text
    assert target.sign_in(client, NEW_PASSWORD).status_code == 200
    [entry] = _audits("users.staff_account.setup_link_reissued")
    assert (entry.object_id, entry.reason) == (target.user_id, REASON)
    assert token not in str(entry.details) and token not in str(entry.reason)
    replay = client.post(SETUP, json={"setup_token": token, "password": NEW_PASSWORD})
    assert_error_response(replay, status=410, error_code="SETUP_TOKEN_INVALID")


def test_an_app_user_and_an_unknown_id_are_not_staff(
    client: TestClient, integration_settings: Any
) -> None:
    app_user = create_authenticated_user(client, integration_settings)
    headers = _headers(client, Staff("super_admin"))

    for target in (app_user.id, uuid4()):
        for action in ("disable", "enable", "setup-link", "session-revocation"):
            response = _post(client, headers, target, action)
            assert_error_response(response, status=404, error_code="ADMIN_STAFF_NOT_FOUND")
        role = client.put(
            f"{ACCOUNTS}/{target}/role", headers=headers, json={"role": "admin", "reason": REASON}
        )
        assert_error_response(role, status=404, error_code="ADMIN_STAFF_NOT_FOUND")
    assert _user(app_user.id).role == "user"


def test_the_reason_is_required(client: TestClient) -> None:
    target = Staff("moderator")
    headers = _headers(client, Staff("super_admin"))

    short = client.post(
        f"{ACCOUNTS}/{target.user_id}/disable", headers=headers, json={"reason": "no"}
    )
    missing = client.post(f"{ACCOUNTS}/{target.user_id}/disable", headers=headers, json={})

    assert (short.status_code, missing.status_code) == (422, 422)
