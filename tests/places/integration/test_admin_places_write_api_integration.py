"""`admin_places_create_place` through the real app and the migrated tables (story 11-6): a venue
and a nature place are stored with their children, the district comes from the point, the audit
entry is written and the refusals leave nothing behind."""

from collections.abc import Generator
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from app.modules.places.infrastructure.persistence.sqlalchemy_models import PlaceModel
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.factories.places import CITY_ID
from tests.integration_helpers import auth_headers, run_db_operation
from tests.sms_sign_in import discard_sms, restore_sms

pytestmark = pytest.mark.integration

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    restore_sms(integration_client.app)


def _staff(client: TestClient, role: str) -> tuple[Staff, dict[str, str]]:
    staff = Staff(role)
    response = staff.sign_in(client)
    assert response.status_code == 200
    return staff, auth_headers(response.json()["access_token"])


def _text(ru: str) -> dict[str, Any]:
    return {"ru": ru, "kk": None, "en": None}


def _body(**overrides: Any) -> dict[str, Any]:
    marker = uuid4().hex[:8]
    body: dict[str, Any] = {
        "city_id": str(CITY_ID),
        "district_id": None,
        "kind": "venue",
        "subtype": "cafe",
        "names": {"ru": f"Кофейня {marker}", "kk": f"Кофейня {marker}", "en": f"Cafe {marker}"},
        "short_description": _text("Коротко"),
        "description": None,
        "address": "Almaty, Abay 1",
        "point": {"lat": 43.2567, "lng": 76.9286},
        "opening_hours": {
            day: [{"opens": "10:00", "closes": "22:00"}] if day != "sunday" else [] for day in DAYS
        },
        "hours_exceptions": [
            {"date": "2026-12-31", "is_closed": True, "intervals": [], "note": _text("Новый год")}
        ],
        "access": None,
        "how_to_get": None,
        "tips": None,
        "photos": [],
        "category_ids": [],
        "confirm_checked": False,
    }
    body.update(overrides)
    return body


def _place_count() -> int:
    async def read(session: AsyncSession) -> int:
        return int(await session.scalar(select(func.count()).select_from(PlaceModel)) or 0)

    return run_db_operation(read)


def _audits(object_id: UUID) -> list[AuditActionEntryModel]:
    async def read(session: AsyncSession) -> list[AuditActionEntryModel]:
        rows = await session.execute(
            select(AuditActionEntryModel).where(AuditActionEntryModel.object_id == object_id)
        )
        return list(rows.scalars())

    return run_db_operation(read)


def test_a_moderator_adds_a_venue_checked_today_with_the_district_of_its_point(
    client: TestClient,
) -> None:
    staff, headers = _staff(client, "moderator")

    response = client.post("/v1/admin/places", headers=headers, json=_body())

    assert response.status_code == 201, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminPlaceResponse")
    assert body["state"] == "active"
    assert body["checked_at"] == datetime.now(ZoneInfo("Asia/Almaty")).date().isoformat()
    assert body["not_checked_90_days"] is False
    assert body["district"] is not None
    assert body["opening_hours"]["monday"] == [{"opens": "10:00", "closes": "22:00"}]
    assert body["hours_exceptions"][0]["note"] == {"ru": "Новый год", "kk": None, "en": None}
    assert body["created_by"]["user_id"] == str(staff.user_id)
    entries = _audits(UUID(body["place_id"]))
    assert [entry.action for entry in entries] == ["places.place.create"]


def test_a_nature_place_keeps_its_access_rules(client: TestClient) -> None:
    _, headers = _staff(client, "admin")
    access = {
        "season_text": _text("С мая по октябрь"),
        "season_start": "05-01",
        "season_end": "10-31",
        "entry_text": None,
        "pass_required": True,
    }

    response = client.post(
        "/v1/admin/places",
        headers=headers,
        json=_body(
            kind="nature",
            subtype="park",
            opening_hours=None,
            hours_exceptions=[],
            access=access,
        ),
    )

    assert response.status_code == 201, response.text
    assert_matches_contract_schema(response.json(), "AdminPlaceResponse")
    assert response.json()["access"]["season_start"] == "05-01"
    assert response.json()["opening_hours"] is None


def test_a_refused_place_leaves_no_row_and_support_cannot_write(client: TestClient) -> None:
    _, moderator = _staff(client, "moderator")
    _, support = _staff(client, "support")
    before = _place_count()

    kind_fields = client.post("/v1/admin/places", headers=moderator, json=_body(opening_hours=None))
    unknown_city = client.post(
        "/v1/admin/places", headers=moderator, json=_body(city_id=str(uuid4()))
    )
    forbidden = client.post("/v1/admin/places", headers=support, json=_body())

    assert_error_response(kind_fields, status=422, error_code="PLACE_KIND_FIELDS_INVALID")
    assert_error_response(unknown_city, status=422, error_code="CATALOG_ITEM_INVALID")
    assert_error_response(forbidden, status=403, error_code="FORBIDDEN")
    assert _place_count() == before
