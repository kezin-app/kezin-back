"""`admin_app_configs_list_versions` and `admin_app_configs_update_version` through the real app
and the migrated tables (story 5-6; BRQ-01 S9, S9.3, R15; BRQ-13 R6, R11)."""

from collections.abc import Generator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.pagination.schemas import SortingMethod
from app.core.dependencies import get_audit_service
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_admin_app_version_repository import (
    SqlAlchemyAdminAppVersionRepository,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_models import (
    AppMaintenanceWindowModel,
    AppMapConfigModel,
    AppVersionModel,
)
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, run_db_operation
from tests.sms_sign_in import discard_sms, restore_sms

pytestmark = pytest.mark.integration

LIST_URL = "/v1/admin/app-config/versions"
ACTION = "app_configs.version.updated"
STORE = "https://apps.apple.com/app/id1"
EARLIER = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)


def _seed() -> None:
    async def run(session: AsyncSession) -> None:
        for platform in ("web", "ios", "android"):
            session.add(
                AppVersionModel(
                    platform=platform,
                    latest_version="1.0.0",
                    minimum_version="1.0.0",
                    store_url=None
                    if platform == "web"
                    else f"https://store.example.test/{platform}",
                    updated_at=EARLIER,
                )
            )
        session.add(
            AppMapConfigModel(
                id=1,
                tile_url_template="https://tile.example.test/{z}/{x}/{y}.png",
                attribution_text="© OpenStreetMap contributors",
                attribution_url="https://www.openstreetmap.org/copyright",
                min_zoom=1,
                max_zoom=18,
                default_center_lat=Decimal("43.236392"),
                default_center_lng=Decimal("76.945728"),
            )
        )
        session.add(AppMaintenanceWindowModel(id=1))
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


def _row(platform: str) -> AppVersionModel:
    async def read(session: AsyncSession) -> AppVersionModel:
        row = await session.get(AppVersionModel, platform)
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
    return {
        "latest_version": "1.2.0",
        "minimum_version": "1.1.0",
        "store_url": STORE,
        **overrides,
    }


def test_support_lists_the_three_platforms_sorted_by_platform(client: TestClient) -> None:
    _, headers = _staff(client, "support")

    response = client.get(LIST_URL, headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminAppVersionPageResponse")
    assert [item["platform"] for item in body["items"]] == ["android", "ios", "web"]
    assert body["pagination"]["total_items"] == 3


def test_the_list_sorts_by_platform_only(client: TestClient) -> None:
    _, headers = _staff(client, "moderator")

    descending = client.get(LIST_URL, headers=headers, params={"sorting_method": "desc"})
    bad_key = client.get(LIST_URL, headers=headers, params={"sort_key": "latest_version"})

    assert [item["platform"] for item in descending.json()["items"]] == ["web", "ios", "android"]
    assert_error_response(bad_key, status=422, error_code="INVALID_SORT_KEY")


def test_an_admin_update_saves_the_row_stamps_the_staff_and_audits_before_and_after(
    client: TestClient,
) -> None:
    staff, headers = _staff(client, "admin")

    response = client.put(f"{LIST_URL}/ios", headers=headers, json=_body())

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminAppVersion")
    assert body["platform"] == "ios"
    assert (body["latest_version"], body["minimum_version"], body["store_url"]) == (
        "1.2.0",
        "1.1.0",
        STORE,
    )
    row = _row("ios")
    assert (row.latest_version, row.minimum_version, row.store_url) == ("1.2.0", "1.1.0", STORE)
    assert row.updated_by == staff.user_id
    assert row.updated_at > EARLIER
    assert datetime.fromisoformat(body["updated_at"]) == row.updated_at
    [entry] = _audits()
    assert entry.actor_id == staff.user_id
    assert entry.module == "app_configs"
    assert entry.object_type == "app_version"
    assert entry.object_id is None
    assert entry.details == {
        "platform": "ios",
        "before": {
            "latest_version": "1.0.0",
            "minimum_version": "1.0.0",
            "store_url": "https://store.example.test/ios",
        },
        "after": {"latest_version": "1.2.0", "minimum_version": "1.1.0", "store_url": STORE},
    }


def test_equal_versions_are_accepted(client: TestClient) -> None:
    _, headers = _staff(client, "super_admin")

    response = client.put(
        f"{LIST_URL}/web",
        headers=headers,
        json=_body(latest_version="2.0.0", minimum_version="2.0.0", store_url=None),
    )

    assert response.status_code == 200, response.text
    assert response.json()["store_url"] is None


def test_a_minimum_above_the_latest_changes_nothing(client: TestClient) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(
        f"{LIST_URL}/ios",
        headers=headers,
        json=_body(latest_version="1.9.0", minimum_version="1.10.0"),
    )

    body = assert_error_response(
        response, status=422, error_code="APP_CONFIG_VERSION_ORDER_INVALID"
    )
    assert body["details"]["field_errors"][0]["field_name"] == "minimum_version"
    assert _row("ios").latest_version == "1.0.0"
    assert _audits() == []


@pytest.mark.parametrize(
    ("platform", "body"),
    [
        ("ios", _body(latest_version="1.0")),
        ("ios", _body(minimum_version="v1.0.0")),
        ("ios", _body(latest_version="\u0661.0.0")),
        ("ios", _body(latest_version="1.0." + "0" * 17)),
        ("desktop", _body()),
        ("ios", _body(store_url="apps.apple.com/app/id1")),
        ("ios", _body(store_url="ftp://apps.apple.com/app/id1")),
        ("ios", _body(store_url="https://" + "a" * 500)),
        ("ios", {**_body(), "updated_by": "00000000-0000-0000-0000-000000000000"}),
    ],
)
def test_a_body_outside_the_schema_is_a_validation_failure(
    client: TestClient, platform: str, body: dict[str, Any]
) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(f"{LIST_URL}/{platform}", headers=headers, json=body)

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert _audits() == []


@pytest.mark.parametrize("role", ["moderator", "support"])
def test_a_moderator_or_support_cannot_update(client: TestClient, role: str) -> None:
    _, headers = _staff(client, role)

    response = client.put(f"{LIST_URL}/ios", headers=headers, json=_body())

    assert_error_response(response, status=403, error_code="FORBIDDEN")
    assert _row("ios").latest_version == "1.0.0"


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
        response = client.put(f"{LIST_URL}/ios", headers=headers, json=_body())
    finally:
        overrides.pop(get_audit_service, None)

    assert response.status_code == 500
    row = _row("ios")
    assert (row.latest_version, row.minimum_version, row.updated_by) == ("1.0.0", "1.0.0", None)


def test_raising_the_minimum_makes_the_update_mandatory_for_older_installs(
    client: TestClient,
) -> None:
    _, headers = _staff(client, "admin")

    saved = client.put(f"{LIST_URL}/ios", headers=headers, json=_body())
    gate = client.get(
        "/v1/app-config",
        headers={
            "X-Client-Platform": "ios",
            "X-App-Version": "1.0.0",
            "X-Client-Instance": "synthetic-instance-0001",
        },
    )

    assert saved.status_code == 200, saved.text
    assert gate.status_code == 200, gate.text
    assert gate.json()["version_gate"]["update"] == "mandatory"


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
        repository = SqlAlchemyAdminAppVersionRepository(session)

        locked = await repository.lock_version("android")
        with pytest.raises(LookupError):
            await repository.lock_version("desktop")
        updated = await repository.update_version(
            "android",
            latest_version="3.1.0",
            minimum_version="3.0.0",
            store_url="https://play.example.test/app",
            staff_id=staff_id,
            now=now,
        )
        page, total = await repository.list_page(
            sort_key="platform", sorting_method=SortingMethod.ASC, offset=1, limit=1
        )

        assert locked is not None and locked.latest_version == "1.0.0"
        assert (updated.latest_version, updated.minimum_version, updated.updated_at) == (
            "3.1.0",
            "3.0.0",
            now,
        )
        stored = await session.get(AppVersionModel, "android")
        assert stored is not None and stored.updated_by == staff_id
        assert [row.platform for row in page] == ["ios"]
        assert total == 3

    _rolled_back(scenario)


def test_the_list_pages_with_the_total_of_all_rows(client: TestClient) -> None:
    _, headers = _staff(client, "support")

    second = client.get(LIST_URL, headers=headers, params={"limit": 1, "page_number": 2})
    past_end = client.get(LIST_URL, headers=headers, params={"limit": 1, "page_number": 9})

    assert second.status_code == 200, second.text
    assert [item["platform"] for item in second.json()["items"]] == ["ios"]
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


@pytest.mark.parametrize("role", ["super_admin", "admin", "moderator", "support"])
def test_every_staff_role_reads_the_list(client: TestClient, role: str) -> None:
    _, headers = _staff(client, role)

    response = client.get(LIST_URL, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["pagination"]["total_items"] == 3


@pytest.mark.parametrize(
    "body",
    [
        _body(latest_version="01.2.0"),
        _body(minimum_version="1.02.0"),
        _body(store_url="http://store.example.test/ios"),
    ],
)
def test_a_leading_zero_or_an_http_store_url_is_a_validation_failure(
    client: TestClient, body: dict[str, Any]
) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(f"{LIST_URL}/ios", headers=headers, json=body)

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert _audits() == []
