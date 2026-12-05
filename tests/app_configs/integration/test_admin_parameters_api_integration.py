"""`admin_app_configs_list_parameters` and `admin_app_configs_update_parameter` through the real
app and the migrated tables (story 5-8; BRQ-04 S1.5, A14; BRQ-13 R3, R4, R6)."""

from collections.abc import Generator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.pagination.schemas import SortingMethod
from app.core.dependencies import get_audit_service
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_admin_app_parameter_repository import (
    SqlAlchemyAdminAppParameterRepository,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_models import (
    AppParameterModel,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAppParameterRepository,
)
from app.modules.app_configs.public.app_config_reader import AppConfigsAppConfigReader
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, run_db_operation
from tests.sms_sign_in import discard_sms, restore_sms

pytestmark = pytest.mark.integration

LIST_URL = "/v1/admin/app-config/parameters"
ACTION = "app_configs.parameter.updated"
FLAG = "events.pilot_pre_review_enabled"
COUNT = "events.synthetic_count"
REASON = "The pilot review period is over"
EARLIER = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)


def _seed() -> None:
    async def run(session: AsyncSession) -> None:
        session.add_all(
            [
                AppParameterModel(
                    key=FLAG,
                    value_type="bool",
                    bool_value=True,
                    description="New meetups wait for moderator review during the pilot.",
                    updated_at=EARLIER,
                ),
                AppParameterModel(
                    key=COUNT,
                    value_type="int",
                    int_value=3,
                    description="Synthetic integer parameter.",
                    updated_at=EARLIER,
                ),
                AppParameterModel(
                    key="analytics.synthetic_flag",
                    value_type="bool",
                    bool_value=False,
                    description="Synthetic boolean parameter.",
                    updated_at=EARLIER,
                ),
            ]
        )
        await session.commit()

    run_db_operation(run)


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    _seed()
    yield integration_client
    restore_sms(integration_client.app)


def _staff(client: TestClient, role: str) -> tuple[Staff, dict[str, str]]:
    staff = Staff(role)
    response = staff.sign_in(client)
    assert response.status_code == 200
    return staff, auth_headers(response.json()["access_token"])


def _row(key: str) -> AppParameterModel:
    async def read(session: AsyncSession) -> AppParameterModel:
        row = await session.get(AppParameterModel, key)
        assert row is not None
        return row

    return run_db_operation(read)


def _audits() -> list[AuditActionEntryModel]:
    async def read(session: AsyncSession) -> list[AuditActionEntryModel]:
        rows = await session.execute(
            select(AuditActionEntryModel)
            .where(AuditActionEntryModel.action == ACTION)
            .order_by(AuditActionEntryModel.seq)
        )
        return list(rows.scalars())

    return run_db_operation(read)


def _body(**overrides: Any) -> dict[str, Any]:
    return {"bool_value": False, "int_value": None, "reason": REASON, **overrides}


def test_support_lists_the_parameters_sorted_by_key(client: TestClient) -> None:
    _, headers = _staff(client, "support")

    response = client.get(LIST_URL, headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminAppParameterPageResponse")
    assert [item["key"] for item in body["items"]] == ["analytics.synthetic_flag", FLAG, COUNT]
    assert body["pagination"]["total_items"] == 3
    flag = body["items"][1]
    assert (flag["value_type"], flag["bool_value"], flag["int_value"]) == ("bool", True, None)


def test_the_list_sorts_by_key_only(client: TestClient) -> None:
    _, headers = _staff(client, "moderator")

    descending = client.get(LIST_URL, headers=headers, params={"sorting_method": "desc"})
    bad_key = client.get(LIST_URL, headers=headers, params={"sort_key": "value_type"})

    assert descending.status_code == 200, descending.text
    assert [item["key"] for item in descending.json()["items"]] == [
        COUNT,
        FLAG,
        "analytics.synthetic_flag",
    ]
    assert_error_response(bad_key, status=422, error_code="INVALID_SORT_KEY")


def test_an_admin_ends_the_pilot_review_with_an_audited_update(client: TestClient) -> None:
    staff, headers = _staff(client, "admin")

    response = client.put(f"{LIST_URL}/{FLAG}", headers=headers, json=_body())

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminAppParameter")
    assert (body["key"], body["value_type"], body["bool_value"], body["int_value"]) == (
        FLAG,
        "bool",
        False,
        None,
    )
    assert body["description"] == "New meetups wait for moderator review during the pilot."
    row = _row(FLAG)
    assert (row.value_type, row.bool_value, row.int_value) == ("bool", False, None)
    assert row.updated_by == staff.user_id
    assert row.updated_at > EARLIER
    assert datetime.fromisoformat(body["updated_at"]) == row.updated_at
    [entry] = _audits()
    assert entry.actor_id == staff.user_id
    assert entry.module == "app_configs"
    assert entry.object_type == "app_parameter"
    assert entry.object_id is None
    assert entry.reason == REASON
    assert entry.details == {
        "key": FLAG,
        "value_type": "bool",
        "before": {"bool_value": True, "int_value": None},
        "after": {"bool_value": False, "int_value": None},
    }


def test_a_saved_false_is_what_the_reader_returns(client: TestClient) -> None:
    _, headers = _staff(client, "super_admin")

    response = client.put(f"{LIST_URL}/{FLAG}", headers=headers, json=_body())

    assert response.status_code == 200, response.text

    async def read(session: AsyncSession) -> bool:
        reader = AppConfigsAppConfigReader(SqlAlchemyAppParameterRepository(session))
        return await reader.get_bool(FLAG)

    assert run_db_operation(read) is False


def test_an_int_parameter_is_updated(client: TestClient) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(
        f"{LIST_URL}/{COUNT}", headers=headers, json=_body(bool_value=None, int_value=7)
    )

    assert response.status_code == 200, response.text
    assert (response.json()["int_value"], response.json()["bool_value"]) == (7, None)
    assert _row(COUNT).int_value == 7


def test_an_unknown_key_is_not_found_and_not_audited(client: TestClient) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(f"{LIST_URL}/events.no_such_key", headers=headers, json=_body())

    assert_error_response(response, status=404, error_code="APP_CONFIG_KEY_UNKNOWN")
    assert _audits() == []


@pytest.mark.parametrize(
    ("key", "body", "field_name"),
    [
        (FLAG, _body(bool_value=None, int_value=1), "int_value"),
        (FLAG, _body(bool_value=None, int_value=None), "bool_value"),
        (FLAG, _body(bool_value=False, int_value=1), "int_value"),
        (COUNT, _body(bool_value=True, int_value=None), "bool_value"),
        (COUNT, _body(bool_value=None, int_value=None), "int_value"),
    ],
)
def test_a_value_of_the_wrong_type_changes_nothing(
    client: TestClient, key: str, body: dict[str, Any], field_name: str
) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(f"{LIST_URL}/{key}", headers=headers, json=body)

    error = assert_error_response(response, status=422, error_code="APP_CONFIG_VALUE_TYPE_MISMATCH")
    assert error["details"]["field_errors"][0]["field_name"] == field_name
    flag, count = _row(FLAG), _row(COUNT)
    assert (flag.bool_value, flag.int_value, flag.updated_by) == (True, None, None)
    assert (count.bool_value, count.int_value, count.updated_by) == (None, 3, None)
    assert _audits() == []


def test_an_unknown_key_with_a_wrong_type_body_is_not_found(client: TestClient) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(
        f"{LIST_URL}/events.no_such_key",
        headers=headers,
        json=_body(bool_value=None, int_value=None),
    )

    assert_error_response(response, status=404, error_code="APP_CONFIG_KEY_UNKNOWN")
    assert _audits() == []


@pytest.mark.parametrize(
    ("key", "body"),
    [
        ("Events.X", _body()),
        ("events", _body()),
        ("events." + "a" * 80, _body()),
        (FLAG, _body(reason="four")),
        (FLAG, _body(bool_value=1)),
        (COUNT, _body(bool_value=None, int_value=True)),
        (COUNT, _body(bool_value=None, int_value=2**31)),
        (COUNT, _body(bool_value=None, int_value=-(2**31) - 1)),
        (COUNT, _body(bool_value=None, int_value=7.5)),
        (FLAG, {"bool_value": False, "reason": REASON}),
        (FLAG, {**_body(), "value_type": "int"}),
    ],
)
def test_a_request_outside_the_schema_is_a_validation_failure(
    client: TestClient, key: str, body: dict[str, Any]
) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(f"{LIST_URL}/{key}", headers=headers, json=body)

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert _audits() == []


@pytest.mark.parametrize("role", ["moderator", "support"])
def test_a_moderator_or_support_cannot_update(client: TestClient, role: str) -> None:
    _, headers = _staff(client, role)

    response = client.put(f"{LIST_URL}/{FLAG}", headers=headers, json=_body())

    assert_error_response(response, status=403, error_code="FORBIDDEN")
    assert _row(FLAG).bool_value is True
    assert _audits() == []


class _FailingAuditService:
    async def record_action(self, session: AsyncSession, entry: Any) -> UUID:
        raise RuntimeError("synthetic audit insert failure")

    async def record_access(self, session: AsyncSession, entry: Any) -> UUID:
        raise RuntimeError("synthetic audit insert failure")


def test_a_failing_audit_insert_leaves_the_row_unchanged(client: TestClient) -> None:
    _, headers = _staff(client, "admin")
    overrides = client.app.dependency_overrides  # type: ignore[attr-defined]
    overrides[get_audit_service] = _FailingAuditService
    try:
        response = client.put(f"{LIST_URL}/{FLAG}", headers=headers, json=_body())
    finally:
        overrides.pop(get_audit_service, None)

    assert response.status_code == 500
    row = _row(FLAG)
    assert (row.bool_value, row.updated_by, row.updated_at) == (True, None, EARLIER)


def _rolled_back(scenario: Any) -> None:
    async def run(session: AsyncSession) -> None:
        try:
            await scenario(session)
        finally:
            await session.rollback()

    run_db_operation(run)


def test_the_repository_locks_updates_and_pages_the_rows(client: TestClient) -> None:
    staff_id = UUID("00000000-0000-4000-8000-000000000001")
    now = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)

    async def scenario(session: AsyncSession) -> None:
        repository = SqlAlchemyAdminAppParameterRepository(session)

        locked = await repository.lock(COUNT)
        missing = await repository.lock("events.no_such_key")
        updated = await repository.update(
            COUNT, bool_value=None, int_value=11, staff_id=staff_id, now=now
        )
        page, total = await repository.list_page(
            sort_key="key", sorting_method=SortingMethod.ASC, offset=1, limit=1
        )

        assert locked is not None and (locked.value_type, locked.int_value) == ("int", 3)
        assert missing is None
        assert (updated.value_type, updated.int_value, updated.updated_at) == ("int", 11, now)
        assert updated.description == "Synthetic integer parameter."
        stored = await session.get(AppParameterModel, COUNT)
        assert stored is not None and stored.updated_by == staff_id
        assert [row.key for row in page] == [FLAG]
        assert total == 3

    _rolled_back(scenario)


def test_the_list_pages_with_the_total_of_all_rows(client: TestClient) -> None:
    _, headers = _staff(client, "support")

    second = client.get(LIST_URL, headers=headers, params={"limit": 1, "page_number": 2})
    past_end = client.get(LIST_URL, headers=headers, params={"limit": 1, "page_number": 9})

    assert second.status_code == 200, second.text
    assert [item["key"] for item in second.json()["items"]] == [FLAG]
    assert second.json()["pagination"] == {
        "page": 2,
        "limit": 1,
        "total_items": 3,
        "total_pages": 3,
        "has_next": True,
        "has_previous": True,
    }
    assert past_end.status_code == 200, past_end.text
    assert past_end.json()["items"] == []
    assert past_end.json()["pagination"]["total_items"] == 3


def test_an_integral_number_and_a_padded_reason_are_stored_normalized(client: TestClient) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(
        f"{LIST_URL}/{COUNT}",
        headers=headers,
        json=_body(bool_value=None, int_value=7.0, reason=f"  {REASON} "),
    )

    assert response.status_code == 200, response.text
    assert response.json()["int_value"] == 7
    assert _row(COUNT).int_value == 7
    [entry] = _audits()
    assert entry.reason == REASON


@pytest.mark.parametrize("reason", ["      ", "Pilot\x00over"])
def test_a_blank_or_nul_reason_is_a_validation_failure(client: TestClient, reason: str) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(f"{LIST_URL}/{FLAG}", headers=headers, json=_body(reason=reason))

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert _audits() == []


@pytest.mark.parametrize("role", ["super_admin", "admin", "moderator", "support"])
def test_every_staff_role_reads_the_list(client: TestClient, role: str) -> None:
    _, headers = _staff(client, role)

    response = client.get(LIST_URL, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["pagination"]["total_items"] == 3
