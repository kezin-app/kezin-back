"""`admin_app_configs_get_map_config` and `admin_app_configs_update_map_config` through the real
app and the migrated tables (story 5-7; BRQ-14 S3.4, R7, AC7, AC8, A8; BRQ-13 R6)."""

from collections.abc import Generator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_audit_service
from app.modules.app_configs.application.use_cases.get_map_config import GetMapConfigUseCase
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_admin_map_config_repository import (
    SqlAlchemyAdminMapConfigRepository,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_models import (
    AppMaintenanceWindowModel,
    AppMapConfigModel,
)
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import (
    AuditAccessEntryModel,
    AuditActionEntryModel,
)
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, run_db_operation
from tests.sms_sign_in import discard_sms, restore_sms

pytestmark = pytest.mark.integration

URL = "/v1/admin/app-config/map"
ACTION = "app_configs.map_config.updated"
OSM_TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
OSM_CREDIT = "© OpenStreetMap contributors"
OSM_COPYRIGHT = "https://www.openstreetmap.org/copyright"
MAPTILER = "https://api.maptiler.com/maps/streets/{z}/{x}/{y}.png?key=pk123"
EARLIER = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)


def _seed() -> None:
    async def run(session: AsyncSession) -> None:
        session.add(
            AppMapConfigModel(
                id=1,
                tile_url_template=OSM_TILES,
                attribution_text=OSM_CREDIT,
                attribution_url=OSM_COPYRIGHT,
                min_zoom=1,
                max_zoom=19,
                default_center_lat=Decimal("43.236392"),
                default_center_lng=Decimal("76.945728"),
                updated_at=EARLIER,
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


def _row() -> AppMapConfigModel:
    async def read(session: AsyncSession) -> AppMapConfigModel:
        row = await session.get(AppMapConfigModel, 1)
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


def _access_entries() -> int:
    async def read(session: AsyncSession) -> int:
        rows = await session.execute(select(AuditAccessEntryModel))
        return len(list(rows.scalars()))

    return run_db_operation(read)


def _body(**overrides: Any) -> dict[str, Any]:
    return {
        "tile_url_template": MAPTILER,
        "attribution_text": "© MapTiler © OpenStreetMap contributors",
        "attribution_url": "https://www.maptiler.com/copyright/",
        "min_zoom": 3,
        "max_zoom": 18,
        "default_center": {"lat": 43.2389, "lng": 76.8897},
        **overrides,
    }


def _assert_unchanged() -> None:
    row = _row()
    assert (row.tile_url_template, row.attribution_text, row.updated_by) == (
        OSM_TILES,
        OSM_CREDIT,
        None,
    )
    assert _audits() == []


def test_support_reads_the_seeded_map_without_an_access_entry(client: TestClient) -> None:
    _, headers = _staff(client, "support")
    access_before = _access_entries()

    response = client.get(URL, headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminAppMapConfig")
    assert body == {
        "tile_url_template": OSM_TILES,
        "attribution_text": OSM_CREDIT,
        "attribution_url": OSM_COPYRIGHT,
        "min_zoom": 1,
        "max_zoom": 19,
        "default_center": {"lat": 43.236392, "lng": 76.945728},
        "updated_at": body["updated_at"],
    }
    assert datetime.fromisoformat(body["updated_at"]) == EARLIER
    assert _access_entries() == access_before


def test_an_admin_switches_to_maptiler_and_the_app_config_serves_it(client: TestClient) -> None:
    staff, headers = _staff(client, "admin")

    response = client.put(URL, headers=headers, json=_body())
    served = client.get("/v1/app-config", headers={"X-Client-Instance": "synthetic-instance-0001"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminAppMapConfig")
    assert body["tile_url_template"] == MAPTILER
    assert body["default_center"] == {"lat": 43.2389, "lng": 76.8897}
    row = _row()
    assert row.tile_url_template == MAPTILER
    assert (row.min_zoom, row.max_zoom) == (3, 18)
    assert row.updated_by == staff.user_id
    assert row.updated_at > EARLIER
    assert datetime.fromisoformat(body["updated_at"]) == row.updated_at
    [entry] = _audits()
    assert entry.actor_id == staff.user_id
    assert entry.module == "app_configs"
    assert entry.object_type == "map_config"
    assert entry.object_id is None
    assert entry.details == {
        "before": {
            "tile_url_template": OSM_TILES,
            "attribution_text": OSM_CREDIT,
            "attribution_url": OSM_COPYRIGHT,
            "min_zoom": 1,
            "max_zoom": 19,
            "default_center": {"lat": "43.236392", "lng": "76.945728"},
        },
        "after": {
            "tile_url_template": MAPTILER,
            "attribution_text": "© MapTiler © OpenStreetMap contributors",
            "attribution_url": "https://www.maptiler.com/copyright/",
            "min_zoom": 3,
            "max_zoom": 18,
            "default_center": {"lat": "43.238900", "lng": "76.889700"},
        },
    }
    assert served.status_code == 200, served.text
    assert served.json()["map"]["tile_url_template"] == MAPTILER
    assert served.json()["map"]["attribution_text"] == "© MapTiler © OpenStreetMap contributors"


def test_the_centre_is_stored_and_returned_rounded_to_six_decimals(client: TestClient) -> None:
    _, headers = _staff(client, "super_admin")

    response = client.put(
        URL, headers=headers, json=_body(default_center={"lat": 43.12345678, "lng": -76.9999999})
    )

    assert response.status_code == 200, response.text
    assert response.json()["default_center"] == {"lat": 43.123457, "lng": -77.0}
    row = _row()
    assert (row.default_center_lat, row.default_center_lng) == (
        Decimal("43.123457"),
        Decimal("-77.000000"),
    )


@pytest.mark.parametrize(
    "template",
    [
        "https://api.maptiler.com/maps/streets/{z}/{x}.png?key=pk123",
        "http://tile.example.org/{z}/{x}/{y}.png",
        "https://t.example.org/{z}/{x}/{y}.png?u={user_id}",
    ],
)
def test_a_tile_url_breaking_the_rule_changes_nothing(client: TestClient, template: str) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(URL, headers=headers, json=_body(tile_url_template=template))

    body = assert_error_response(response, status=422, error_code="APP_CONFIG_TILE_URL_INVALID")
    assert body["details"]["field_errors"][0]["field_name"] == "tile_url_template"
    _assert_unchanged()


def test_an_attribution_without_the_osm_credit_changes_nothing(client: TestClient) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(URL, headers=headers, json=_body(attribution_text="© MapTiler"))

    body = assert_error_response(response, status=422, error_code="APP_CONFIG_ATTRIBUTION_REQUIRED")
    assert body["details"]["field_errors"][0]["field_name"] == "attribution_text"
    _assert_unchanged()


def test_a_max_zoom_below_the_min_zoom_is_a_validation_failure_on_max_zoom(
    client: TestClient,
) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(URL, headers=headers, json=_body(min_zoom=15, max_zoom=10))

    body = assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert [error["field_name"] for error in body["details"]["field_errors"]] == ["max_zoom"]
    _assert_unchanged()


@pytest.mark.parametrize(
    "body",
    [
        _body(max_zoom=23),
        _body(min_zoom=-1),
        _body(default_center={"lat": 91, "lng": 76.9}),
        _body(default_center={"lat": 43.2, "lng": 181}),
        _body(default_center={"lat": 43.2, "lng": 76.9, "alt": 0}),
        _body(attribution_url="www.maptiler.com/copyright"),
        _body(attribution_url="ftp://www.maptiler.com/copyright"),
        _body(attribution_url="https://" + "a" * 500),
        _body(tile_url_template="https://t.example.org/{z}/{x}/{y}.png?" + "a" * 500),
        _body(attribution_text="© OpenStreetMap contributors" + "a" * 200),
        {**_body(), "updated_by": "00000000-0000-0000-0000-000000000000"},
        {key: value for key, value in _body().items() if key != "default_center"},
    ],
)
def test_a_body_outside_the_schema_is_a_validation_failure(
    client: TestClient, body: dict[str, Any]
) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(URL, headers=headers, json=body)

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    _assert_unchanged()


@pytest.mark.parametrize("role", ["moderator", "support"])
def test_a_moderator_or_support_cannot_update(client: TestClient, role: str) -> None:
    _, headers = _staff(client, role)

    response = client.put(URL, headers=headers, json=_body())

    assert_error_response(response, status=403, error_code="FORBIDDEN")
    _assert_unchanged()


@pytest.mark.parametrize("role", ["super_admin", "admin", "moderator"])
def test_every_staff_role_reads_the_map(client: TestClient, role: str) -> None:
    _, headers = _staff(client, role)

    assert client.get(URL, headers=headers).status_code == 200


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
        response = client.put(URL, headers=headers, json=_body())
    finally:
        overrides.pop(get_audit_service, None)

    assert response.status_code == 500
    _assert_unchanged()


def _rolled_back(scenario: Any) -> None:
    async def run(session: AsyncSession) -> None:
        try:
            await scenario(session)
        finally:
            await session.rollback()

    run_db_operation(run)


def test_the_repository_reads_locks_and_updates_the_row(client: TestClient) -> None:
    staff_id = UUID("00000000-0000-4000-8000-000000000001")
    now = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)

    async def scenario(session: AsyncSession) -> None:
        repository = SqlAlchemyAdminMapConfigRepository(session)

        read = await repository.get()
        locked = await repository.lock()
        updated = await repository.update(
            tile_url_template=MAPTILER,
            attribution_text="© MapTiler © OpenStreetMap contributors",
            attribution_url="https://www.maptiler.com/copyright/",
            min_zoom=2,
            max_zoom=17,
            default_center_lat=Decimal("43.1234567"),
            default_center_lng=Decimal("76.1"),
            staff_id=staff_id,
            now=now,
        )

        assert read == locked
        assert (read.tile_url_template, read.updated_at) == (OSM_TILES, EARLIER)
        assert (updated.tile_url_template, updated.min_zoom, updated.max_zoom) == (
            MAPTILER,
            2,
            17,
        )
        assert updated.updated_at == now
        assert updated.default_center_lat == Decimal("43.123457")
        assert updated.default_center_lng == Decimal("76.100000")
        stored = await session.get(AppMapConfigModel, 1)
        assert stored is not None and stored.updated_by == staff_id

    _rolled_back(scenario)


def test_a_missing_map_row_is_a_lookup_error(client: TestClient) -> None:
    async def scenario(session: AsyncSession) -> None:
        await session.execute(delete(AppMapConfigModel))
        repository = SqlAlchemyAdminMapConfigRepository(session)

        with pytest.raises(LookupError):
            await repository.get()
        with pytest.raises(LookupError):
            await GetMapConfigUseCase(repository).execute()

    _rolled_back(scenario)
    assert _row().tile_url_template == OSM_TILES


@pytest.mark.parametrize(
    "overrides",
    [
        {"min_zoom": 0, "max_zoom": 22},
        {"default_center": {"lat": 90, "lng": 180}},
        {"default_center": {"lat": -90, "lng": -180}},
    ],
)
def test_the_boundary_values_are_accepted(client: TestClient, overrides: dict[str, Any]) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(URL, headers=headers, json=_body(**overrides))

    assert response.status_code == 200, response.text
    assert_matches_contract_schema(response.json(), "AdminAppMapConfig")


@pytest.mark.parametrize(
    "overrides",
    [
        {"min_zoom": -1},
        {"max_zoom": 23},
        {"default_center": {"lat": 90.000001, "lng": 76.9}},
        {"default_center": {"lat": -90.000001, "lng": 76.9}},
        {"default_center": {"lat": 43.2, "lng": 180.000001}},
        {"default_center": {"lat": 43.2, "lng": -180.000001}},
    ],
)
def test_one_past_each_boundary_is_a_validation_failure(
    client: TestClient, overrides: dict[str, Any]
) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(URL, headers=headers, json=_body(**overrides))

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    _assert_unchanged()
