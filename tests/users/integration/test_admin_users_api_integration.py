"""The staff user search and profile against the stack (admin foundation story 13-6; BRQ-13 S3
steps 1-2, R7, R11, AC8).

The consumed ports are the epic-3 interim adapters (no events, no reports); a test overrides one
with a fake through `app.dependency_overrides`. The audit port is the real audits service, so an
access entry is a real `audit_access_entries` row.
"""

from collections.abc import Generator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.common.contracts.open_matters import OpenMatter
from app.core.dependencies import get_open_matters_reader
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditAccessEntryModel
from app.modules.auth.infrastructure.persistence.sqlalchemy_models import AuthIdentityModel
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserConsentRecordModel,
    UserLegalHoldModel,
    UserModel,
)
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

PHONE = "+77011234567"
USERS = "/v1/admin/users"


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    yield integration_client
    integration_client.app.dependency_overrides.pop(get_open_matters_reader, None)  # type: ignore[attr-defined]


def _headers(client: TestClient, role: str) -> dict[str, str]:
    response = Staff(role).sign_in(client)
    assert response.status_code == 200
    return auth_headers(response.json()["access_token"])


def _person(
    display_name: str | None = "Aigerim Seitova",
    *,
    status: str = "active",
    created_at: datetime | None = None,
    phone: str | None = None,
) -> UUID:
    user_id = uuid4()

    async def command(session: Any) -> None:
        session.add(
            UserModel(
                id=user_id,
                role="user",
                status=status,
                display_name=display_name,
                date_of_birth=date(1995, 4, 2),
                city_id=SEED_CITY_ID,
                authorization_version=1,
                created_at=created_at or datetime.now(UTC),
            )
        )
        await session.flush()
        if phone is not None:
            session.add(
                AuthIdentityModel(
                    user_id=user_id, provider="phone", subject=phone, verified_at=datetime.now(UTC)
                )
            )
        await session.commit()

    run_db_operation(command)
    return user_id


def _access_entries(object_id: UUID | None = None) -> list[AuditAccessEntryModel]:
    async def read(session: Any) -> list[AuditAccessEntryModel]:
        statement = select(AuditAccessEntryModel).order_by(AuditAccessEntryModel.occurred_at)
        if object_id is not None:
            statement = statement.where(AuditAccessEntryModel.object_id == object_id)
        return list((await session.execute(statement)).scalars())

    return run_db_operation(read)


def _search(client: TestClient, headers: dict[str, str], **params: Any) -> Any:
    return client.get(USERS, headers=headers, params=params)


def _ids(response: Any) -> list[str]:
    assert response.status_code == 200, response.text
    return [item["user_id"] for item in response.json()["items"]]


# --- search -----------------------------------------------------------------------------------


def test_the_list_matches_the_contract_and_masks_the_phone(client: TestClient) -> None:
    person = _person(phone=PHONE)

    response = _search(client, _headers(client, "support"))

    assert response.status_code == 200
    assert_matches_contract_schema(response.json(), "AdminUserPageResponse")
    [item] = response.json()["items"]
    assert (item["user_id"], item["phone_last4"], item["role"]) == (str(person), "4567", "user")
    assert PHONE not in response.text


def test_a_display_name_search_is_a_case_insensitive_substring_and_escapes_wildcards(
    client: TestClient,
) -> None:
    anna = _person("Anna Petrova")
    _person("Aigerim")
    percent = _person("100% Kezin")
    headers = _headers(client, "admin")

    assert _ids(_search(client, headers, q="petr")) == [str(anna)]
    assert _ids(_search(client, headers, q="100%")) == [str(percent)]
    assert _ids(_search(client, headers, q="_")) == []


def test_a_user_id_search_finds_the_user(client: TestClient) -> None:
    person = _person()
    _person("Other")

    assert _ids(_search(client, _headers(client, "admin"), q=str(person))) == [str(person)]


def test_a_phone_search_finds_the_user_and_logs_the_masked_number(client: TestClient) -> None:
    person = _person(phone=PHONE)
    _person("Other", phone="+77019999999")

    response = _search(client, _headers(client, "moderator"), q=PHONE)

    assert _ids(response) == [str(person)]
    [entry] = _access_entries()
    assert (entry.access_kind, entry.object_id, entry.actor_role) == (
        "phone_search",
        None,
        "moderator",
    )
    assert entry.details == {"masked_phone": "***4567"}
    assert entry.reason == "***4567"
    assert PHONE not in str(entry.details)


def test_a_search_by_name_is_not_access_logged(client: TestClient) -> None:
    _person("Anna")

    _search(client, _headers(client, "admin"), q="Anna")

    assert _access_entries() == []


def test_the_status_filter_and_the_sort_keys(client: TestClient) -> None:
    now = datetime.now(UTC)
    banned = _person("Bbb", status="banned", created_at=now - timedelta(days=2))
    active = _person("Aaa", created_at=now - timedelta(days=1))
    headers = _headers(client, "admin")

    assert _ids(_search(client, headers, status=["banned", "suspended"])) == [str(banned)]
    assert _ids(_search(client, headers)) == [str(active), str(banned)]
    assert _ids(_search(client, headers, sort_key="display_name", sorting_method="asc")) == [
        str(active),
        str(banned),
    ]


def test_an_unknown_sort_key_is_refused(client: TestClient) -> None:
    response = _search(client, _headers(client, "admin"), sort_key="phone")

    assert_error_response(response, status=422, error_code="INVALID_SORT_KEY")


@pytest.mark.parametrize(
    "params",
    [{"q": "+0123", "search_by": "phone"}, {"q": "Anna", "search_by": "user_id"}],
)
def test_a_text_that_does_not_fit_the_mode_is_refused(
    client: TestClient, params: dict[str, str]
) -> None:
    response = _search(client, _headers(client, "admin"), **params)

    assert_error_response(response, status=422, error_code="SEARCH_QUERY_INVALID")
    assert _access_entries() == []


def test_an_event_id_search_with_no_events_is_empty(client: TestClient) -> None:
    _person()

    response = _search(client, _headers(client, "admin"), q=str(uuid4()), search_by="event_id")

    assert _ids(response) == []


def test_pagination_reports_the_total(client: TestClient) -> None:
    for index in range(3):
        _person(f"Person {index}")

    response = _search(client, _headers(client, "admin"), limit=2, page_number=2)

    body = response.json()
    assert len(body["items"]) == 1
    assert (body["pagination"]["total_items"], body["pagination"]["total_pages"]) == (3, 2)


def test_only_a_super_admin_lists_staff(client: TestClient) -> None:
    person = _person()
    staff = Staff("moderator")

    forbidden = _search(client, _headers(client, "admin"), role_kind="staff")
    allowed = _search(client, _headers(client, "super_admin"), role_kind="staff")

    assert_error_response(forbidden, status=403, error_code="FORBIDDEN")
    assert str(staff.user_id) in _ids(allowed)
    assert str(person) not in _ids(allowed)


def test_an_app_user_token_is_refused(client: TestClient, integration_settings: Any) -> None:
    user = create_authenticated_user(client, integration_settings)

    response = client.get(USERS, headers=auth_headers(user.access_token))

    assert_error_response(response, status=403, error_code="FORBIDDEN")


# --- profile ----------------------------------------------------------------------------------


def _profile(client: TestClient, headers: dict[str, str], user_id: UUID, **params: Any) -> Any:
    return client.get(
        f"{USERS}/{user_id}",
        headers=headers,
        params={"access_reason": "case_review", **params},
    )


def _consent(user_id: UUID, consent_type: str, granted: bool, method: str) -> None:
    async def command(session: Any) -> None:
        session.add(
            UserConsentRecordModel(
                user_id=user_id,
                consent_type=consent_type,
                granted=granted,
                documents=[{"document_type": "terms_of_service", "version": "1.0"}],
                method=method,
                recorded_at=datetime.now(UTC),
            )
        )
        await session.commit()

    run_db_operation(command)


def test_an_admin_gets_the_full_view_and_the_entry_names_the_reason(client: TestClient) -> None:
    person = _person(phone=PHONE)
    _consent(person, "c1", True, "registration")
    _consent(person, "c5", False, "text_changed")

    response = _profile(client, _headers(client, "admin"), person)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["view"] == "full"
    assert (body["phone"], body["status"], body["role"]) == (PHONE, "active", "user")
    assert [(c["consent_type"], c["method"]) for c in body["consents"]] == [
        ("c1", "registration"),
        ("c5", "re_consent"),
    ]
    assert body["city"]["id"] == str(SEED_CITY_ID)
    assert body["sign_in_methods"] == ["sms"]
    assert body["stats"]["events_created"] == 0
    assert "date_of_birth" not in body and "gender" not in body
    [entry] = _access_entries(person)
    assert (entry.access_kind, entry.reason, entry.object_type) == (
        "profile_view",
        "case_review",
        "user",
    )


def test_support_and_a_moderator_without_a_case_get_the_basic_view(client: TestClient) -> None:
    person = _person(phone=PHONE)

    for role in ("support", "moderator"):
        body = _profile(client, _headers(client, role), person).json()

        assert body["view"] == "basic"
        assert body["phone_last4"] == "4567"
        assert "phone" not in body and "consents" not in body
    assert len(_access_entries(person)) == 2


def test_a_moderator_with_a_linked_case_gets_the_case_linked_view(client: TestClient) -> None:
    person = _person(phone=PHONE)
    case_id = uuid4()
    _consent(person, "c1", True, "registration")

    class _Reader:
        async def get_open_matters(self, user_id: UUID) -> tuple[OpenMatter, ...]:
            return (OpenMatter(case_id, "reports", "case", ()),)

        async def is_linked_case(self, user_id: UUID, linked: UUID) -> bool:
            return linked == case_id

    client.app.dependency_overrides[get_open_matters_reader] = _Reader  # type: ignore[attr-defined]

    response = _profile(client, _headers(client, "moderator"), person, case_id=str(case_id))

    body = response.json()
    assert (body["view"], body["linked_case_id"], body["phone_last4"]) == (
        "case_linked",
        str(case_id),
        "4567",
    )
    assert len(body["consents"]) == 1
    assert "phone" not in body
    [entry] = _access_entries(person)
    assert entry.case_id == case_id


def test_a_case_that_does_not_link_is_refused_but_the_entry_stays(client: TestClient) -> None:
    person = _person()

    response = _profile(client, _headers(client, "moderator"), person, case_id=str(uuid4()))

    assert_error_response(response, status=422, error_code="ADMIN_CASE_LINK_INVALID")
    [entry] = _access_entries(person)
    assert entry.case_id is None
    assert entry.details == {"case_link": "invalid"}


def test_an_unknown_user_is_404_and_the_entry_stays(client: TestClient) -> None:
    unknown = uuid4()

    response = _profile(client, _headers(client, "admin"), unknown)

    assert_error_response(response, status=404, error_code="USER_NOT_FOUND")
    assert len(_access_entries(unknown)) == 1


def test_the_profile_shows_the_legal_holds_with_their_staff(client: TestClient) -> None:
    person = _person()
    placer = Staff("admin")
    released = datetime.now(UTC)

    async def command(session: Any) -> None:
        session.add(
            UserLegalHoldModel(
                user_id=person,
                reason="Authority request 17",
                case_id=None,
                placed_by=placer.user_id,
                placed_at=released - timedelta(days=1),
                released_at=released,
                released_by=placer.user_id,
                scope="case:x evidence",
                held_module="reports",
                held_object_type="case",
                held_object_ids=[],
            )
        )
        await session.commit()

    run_db_operation(command)

    body = _profile(client, _headers(client, "admin"), person).json()

    [hold] = body["legal_holds"]
    assert hold["reason"] == "Authority request 17"
    assert hold["placed_by"] == {
        "user_id": str(placer.user_id),
        "display_name": "Anna Admin",
        "role": "admin",
    }
    assert hold["released_by"]["user_id"] == str(placer.user_id)


def test_a_suspended_account_shows_a_localized_reason(client: TestClient) -> None:
    person = _person(status="suspended")

    body = _profile(client, _headers(client, "admin"), person).json()

    assert body["status"] == "suspended"
    assert body["status_reason"]


def test_a_staff_profile_is_for_a_super_admin_only(client: TestClient) -> None:
    staff = Staff("support")

    forbidden = _profile(client, _headers(client, "admin"), staff.user_id)
    allowed = _profile(client, _headers(client, "super_admin"), staff.user_id)

    assert_error_response(forbidden, status=403, error_code="FORBIDDEN")
    assert allowed.status_code == 200
    assert allowed.json()["role"] == "support"


def test_the_access_reason_is_required_and_closed(client: TestClient) -> None:
    person = _person()
    headers = _headers(client, "admin")

    missing = client.get(f"{USERS}/{person}", headers=headers)
    unknown = client.get(f"{USERS}/{person}", headers=headers, params={"access_reason": "curious"})

    assert missing.status_code == 422
    assert unknown.status_code == 422
    assert _access_entries() == []
