"""`admin_app_configs_get_maintenance` and `admin_app_configs_update_maintenance` through the
real app and the migrated tables (story 5-10; BRQ-01 S9 step 5, R19; BRQ-13 R6; CA-1)."""

from collections.abc import Generator
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_audit_service
from app.modules.app_configs.application.use_cases.get_maintenance import GetMaintenanceUseCase
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_admin_maintenance_window_repository import (
    SqlAlchemyAdminMaintenanceWindowRepository,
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

URL = "/v1/admin/app-config/maintenance"
ACTION = "app_configs.maintenance_window.updated"
EARLIER = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)
REASON = "Database upgrade"
ALMATY = timezone(timedelta(hours=5))


def _seed() -> None:
    async def run(session: AsyncSession) -> None:
        session.add(
            AppMapConfigModel(
                id=1,
                tile_url_template="https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                attribution_text="© OpenStreetMap contributors",
                attribution_url="https://www.openstreetmap.org/copyright",
                min_zoom=1,
                max_zoom=19,
                default_center_lat=Decimal("43.236392"),
                default_center_lng=Decimal("76.945728"),
            )
        )
        session.add(AppMaintenanceWindowModel(id=1, updated_at=EARLIER))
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


def _row() -> AppMaintenanceWindowModel:
    async def read(session: AsyncSession) -> AppMaintenanceWindowModel:
        row = await session.get(AppMaintenanceWindowModel, 1)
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


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _body(starts_at: datetime | None, ends_at: datetime | None, **overrides: Any) -> dict[str, Any]:
    return {"starts_at": _iso(starts_at), "ends_at": _iso(ends_at), "reason": REASON, **overrides}


def _served_maintenance(client: TestClient) -> Any:
    response = client.get(
        "/v1/app-config", headers={"X-Client-Instance": "synthetic-instance-0001"}
    )
    assert response.status_code == 200, response.text
    return response.json()["maintenance"]


def _assert_unchanged() -> None:
    row = _row()
    assert (row.starts_at, row.ends_at, row.updated_by, row.updated_at) == (
        None,
        None,
        None,
        EARLIER,
    )
    assert _audits() == []


def test_support_reads_the_empty_window_without_an_access_entry(client: TestClient) -> None:
    _, headers = _staff(client, "support")
    access_before = _access_entries()

    response = client.get(URL, headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminAppMaintenance")
    assert (body["starts_at"], body["ends_at"]) == (None, None)
    assert datetime.fromisoformat(body["updated_at"]) == EARLIER
    assert _access_entries() == access_before


def test_an_admin_sets_a_window_and_the_app_config_announces_it(client: TestClient) -> None:
    staff, headers = _staff(client, "admin")
    now = datetime.now(UTC).replace(microsecond=0)
    starts_at, ends_at = now + timedelta(hours=2), now + timedelta(hours=4)

    response = client.put(
        URL, headers=headers, json=_body(starts_at.astimezone(ALMATY), ends_at.astimezone(ALMATY))
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminAppMaintenance")
    assert datetime.fromisoformat(body["starts_at"]) == starts_at
    assert datetime.fromisoformat(body["ends_at"]) == ends_at
    assert datetime.fromisoformat(body["starts_at"]).utcoffset() == timedelta(0)
    row = _row()
    assert (row.starts_at, row.ends_at) == (starts_at, ends_at)
    assert row.updated_by == staff.user_id
    assert row.updated_at > EARLIER
    assert datetime.fromisoformat(body["updated_at"]) == row.updated_at
    [entry] = _audits()
    assert entry.actor_id == staff.user_id
    assert entry.module == "app_configs"
    assert entry.object_type == "maintenance_window"
    assert entry.object_id is None
    assert entry.reason == REASON
    assert entry.details == {
        "before": {"starts_at": None, "ends_at": None},
        "after": {"starts_at": starts_at.isoformat(), "ends_at": ends_at.isoformat()},
    }
    served = _served_maintenance(client)
    assert served["is_active"] is False
    assert datetime.fromisoformat(served["starts_at"]) == starts_at
    assert datetime.fromisoformat(served["ends_at"]) == ends_at


def test_a_running_window_is_saved_and_clearing_it_removes_the_announcement(
    client: TestClient,
) -> None:
    _, headers = _staff(client, "super_admin")
    now = datetime.now(UTC)

    running = client.put(
        URL, headers=headers, json=_body(now - timedelta(hours=1), now + timedelta(hours=1))
    )
    assert running.status_code == 200, running.text
    assert _served_maintenance(client)["is_active"] is True

    cleared = client.put(URL, headers=headers, json=_body(None, None))

    assert cleared.status_code == 200, cleared.text
    assert (cleared.json()["starts_at"], cleared.json()["ends_at"]) == (None, None)
    row = _row()
    assert (row.starts_at, row.ends_at) == (None, None)
    assert len(_audits()) == 2
    assert _audits()[1].details["after"] == {"starts_at": None, "ends_at": None}
    assert _served_maintenance(client) is None


def test_clearing_an_empty_window_is_still_written_and_audited(client: TestClient) -> None:
    staff, headers = _staff(client, "admin")

    response = client.put(URL, headers=headers, json=_body(None, None))

    assert response.status_code == 200, response.text
    assert (response.json()["starts_at"], response.json()["ends_at"]) == (None, None)
    row = _row()
    assert (row.starts_at, row.ends_at, row.updated_by) == (None, None, staff.user_id)
    assert row.updated_at > EARLIER
    [entry] = _audits()
    assert entry.reason == REASON
    assert entry.details == {
        "before": {"starts_at": None, "ends_at": None},
        "after": {"starts_at": None, "ends_at": None},
    }


@pytest.mark.parametrize(
    ("offsets", "field_name"),
    [
        ((None, timedelta(hours=4)), "starts_at"),
        ((timedelta(hours=2), None), "ends_at"),
        ((timedelta(hours=4), timedelta(hours=4)), "ends_at"),
        ((timedelta(hours=4), timedelta(hours=2)), "ends_at"),
        ((-timedelta(hours=3), -timedelta(hours=1)), "ends_at"),
        ((timedelta(hours=1), timedelta(days=7, hours=2)), "ends_at"),
    ],
)
def test_an_invalid_window_changes_nothing(
    client: TestClient, offsets: tuple[timedelta | None, timedelta | None], field_name: str
) -> None:
    _, headers = _staff(client, "admin")
    now = datetime.now(UTC)
    starts_at, ends_at = (None if offset is None else now + offset for offset in offsets)

    response = client.put(URL, headers=headers, json=_body(starts_at, ends_at))

    body = assert_error_response(
        response, status=422, error_code="APP_CONFIG_MAINTENANCE_WINDOW_INVALID"
    )
    assert [error["field_name"] for error in body["details"]["field_errors"]] == [field_name]
    _assert_unchanged()


_LATER = datetime(2030, 1, 1, 10, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "body",
    [
        {"starts_at": "2030-01-01T10:00:00", "ends_at": "2030-01-01T12:00:00", "reason": REASON},
        _body(_LATER, _LATER + timedelta(hours=2), reason="four"),
        {"starts_at": _iso(_LATER), "reason": REASON},
        {"starts_at": None, "ends_at": None},
        {**_body(_LATER, _LATER + timedelta(hours=2)), "is_active": True},
        _body(_LATER, _LATER + timedelta(hours=2), reason="      "),
        _body(_LATER, _LATER + timedelta(hours=2), reason="Upgrade\x00"),
        {"starts_at": _iso(_LATER), "ends_at": "9999-12-31T23:00:00-05:00", "reason": REASON},
        {"starts_at": "0001-01-01T01:00:00+05:00", "ends_at": _iso(_LATER), "reason": REASON},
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
    now = datetime.now(UTC)

    response = client.put(
        URL, headers=headers, json=_body(now + timedelta(hours=2), now + timedelta(hours=4))
    )

    assert_error_response(response, status=403, error_code="FORBIDDEN")
    _assert_unchanged()


@pytest.mark.parametrize("role", ["super_admin", "admin", "moderator"])
def test_every_staff_role_reads_the_window(client: TestClient, role: str) -> None:
    _, headers = _staff(client, role)

    assert client.get(URL, headers=headers).status_code == 200


class _FailingAuditService:
    async def record_action(self, session: AsyncSession, entry: Any) -> UUID:
        raise RuntimeError("synthetic audit insert failure")

    async def record_access(self, session: AsyncSession, entry: Any) -> UUID:
        raise RuntimeError("synthetic audit insert failure")


def test_a_failing_audit_insert_leaves_the_row_unchanged(client: TestClient) -> None:
    _, headers = _staff(client, "admin")
    now = datetime.now(UTC)
    overrides = client.app.dependency_overrides  # type: ignore[attr-defined]
    overrides[get_audit_service] = _FailingAuditService
    try:
        response = client.put(
            URL, headers=headers, json=_body(now + timedelta(hours=2), now + timedelta(hours=4))
        )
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
        repository = SqlAlchemyAdminMaintenanceWindowRepository(session)

        read = await repository.get()
        locked = await repository.lock()
        updated = await repository.update(
            starts_at=now + timedelta(hours=2),
            ends_at=now + timedelta(hours=4),
            staff_id=staff_id,
            now=now,
        )
        cleared = await repository.update(starts_at=None, ends_at=None, staff_id=staff_id, now=now)

        assert read == locked
        assert (read.starts_at, read.ends_at, read.updated_at) == (None, None, EARLIER)
        assert (updated.starts_at, updated.ends_at, updated.updated_at) == (
            now + timedelta(hours=2),
            now + timedelta(hours=4),
            now,
        )
        assert (cleared.starts_at, cleared.ends_at) == (None, None)
        stored = await session.get(AppMaintenanceWindowModel, 1)
        assert stored is not None and stored.updated_by == staff_id

    _rolled_back(scenario)


def test_a_missing_row_is_a_lookup_error_for_get_and_update(client: TestClient) -> None:
    async def scenario(session: AsyncSession) -> None:
        await session.execute(delete(AppMaintenanceWindowModel))
        repository = SqlAlchemyAdminMaintenanceWindowRepository(session)

        with pytest.raises(LookupError):
            await repository.get()
        with pytest.raises(LookupError):
            await GetMaintenanceUseCase(repository).execute()
        with pytest.raises(LookupError):
            await repository.update(starts_at=None, ends_at=None, staff_id=UUID(int=1), now=EARLIER)

    _rolled_back(scenario)
    assert _row().updated_at == EARLIER
