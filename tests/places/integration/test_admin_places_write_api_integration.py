"""`admin_places_create_place`, `_update_place`, `_archive_place` and `_restore_place` through the real app and the migrated tables (story 11-6): a venue
and a nature place are stored with their children, the district comes from the point, the audit
entry is written and the refusals leave nothing behind."""

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.outbox.models import OutboxEventModel
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from app.modules.places.infrastructure.persistence.sqlalchemy_models import PlaceModel
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.factories.places import CITY_ID, seed_place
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
            select(AuditActionEntryModel)
            .where(AuditActionEntryModel.object_id == object_id)
            .order_by(AuditActionEntryModel.seq)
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


def _place_events(place_id: UUID) -> list[OutboxEventModel]:
    async def read(session: AsyncSession) -> list[OutboxEventModel]:
        rows = await session.execute(
            select(OutboxEventModel)
            .where(OutboxEventModel.aggregate_id == place_id)
            .order_by(OutboxEventModel.aggregate_seq)
        )
        return list(rows.scalars())

    return run_db_operation(read)


def test_an_update_of_the_hours_checks_the_place_today_and_tells_events(
    client: TestClient,
) -> None:
    _, headers = _staff(client, "admin")
    created = client.post("/v1/admin/places", headers=headers, json=_body()).json()
    place_id = created["place_id"]
    body = _body(names=created["names"], expected_updated_at=created["updated_at"])
    unchanged = client.put(f"/v1/admin/places/{place_id}", headers=headers, json=body)
    body["expected_updated_at"] = unchanged.json()["updated_at"]
    body["opening_hours"]["sunday"] = [{"opens": "12:00", "closes": "18:00"}]
    body["tips"] = _text("Приходите утром")

    response = client.put(f"/v1/admin/places/{place_id}", headers=headers, json=body)

    assert unchanged.status_code == 200, unchanged.text
    assert response.status_code == 200, response.text
    assert_matches_contract_schema(response.json(), "AdminPlaceResponse")
    assert response.json()["opening_hours"]["sunday"] == [{"opens": "12:00", "closes": "18:00"}]
    events = _place_events(UUID(place_id))
    assert [event.name for event in events] == ["places.place.updated"]
    payload = events[0].payload
    assert payload["changed_fields"] == ["opening_hours", "tips"]
    assert payload["hours_changed"] is True
    assert [entry.action for entry in _audits(UUID(place_id))] == [
        "places.place.create",
        "places.place.update",
    ]


def test_an_archived_place_cannot_be_edited(client: TestClient) -> None:
    _, headers = _staff(client, "moderator")

    async def seed(session: AsyncSession) -> UUID:
        place = await seed_place(session, state="archived")
        place_id: UUID = place.id
        await session.commit()
        return place_id

    place_id = run_db_operation(seed)

    body = _body(expected_updated_at=datetime.now(UTC).isoformat())
    archived = client.put(f"/v1/admin/places/{place_id}", headers=headers, json=body)
    unknown = client.put(f"/v1/admin/places/{uuid4()}", headers=headers, json=body)

    assert_error_response(archived, status=409, error_code="PLACE_ARCHIVED")
    assert_error_response(unknown, status=404, error_code="PLACE_NOT_FOUND")


def test_an_archived_place_leaves_the_app_list_stays_readable_and_comes_back(
    client: TestClient,
) -> None:
    _, headers = _staff(client, "moderator")
    created = client.post("/v1/admin/places", headers=headers, json=_body()).json()
    place_id = created["place_id"]
    reason = {"reason": "Closed for renovation"}

    archived = client.post(f"/v1/admin/places/{place_id}/archive", headers=headers, json=reason)
    again = client.post(f"/v1/admin/places/{place_id}/archive", headers=headers, json=reason)
    listed = client.get("/v1/places", params={"q": created["names"]["ru"][-8:]})
    detail = client.get(f"/v1/places/{place_id}")
    restored = client.post(f"/v1/admin/places/{place_id}/restore", headers=headers, json=reason)
    not_archived = client.post(f"/v1/admin/places/{place_id}/restore", headers=headers, json=reason)

    assert archived.status_code == 200, archived.text
    assert archived.json()["state"] == "archived"
    assert archived.json()["archived_at"] is not None
    assert_error_response(again, status=409, error_code="PLACE_ARCHIVED")
    assert listed.json()["items"] == []
    assert detail.json()["state"] == "archived"
    assert restored.status_code == 200, restored.text
    assert (restored.json()["state"], restored.json()["archived_at"]) == ("active", None)
    assert_error_response(not_archived, status=409, error_code="PLACE_NOT_ARCHIVED")
    events = _place_events(UUID(place_id))
    assert [event.name for event in events] == ["places.place.archived", "places.place.updated"]
    assert events[1].payload["changed_fields"] == ["state"]
    audits = [entry.action for entry in _audits(UUID(place_id))]
    assert audits == ["places.place.create", "places.place.archive", "places.place.restore"]


def test_a_save_against_an_outdated_place_is_refused_and_writes_nothing(
    client: TestClient,
) -> None:
    _, headers = _staff(client, "moderator")
    created = client.post("/v1/admin/places", headers=headers, json=_body()).json()
    place_id = created["place_id"]
    url = f"/v1/admin/places/{place_id}"
    reason = {"reason": "Closed for renovation"}

    def save(expected: str, **changes: Any) -> Any:
        body = _body(names=created["names"], expected_updated_at=expected, **changes)
        return client.put(url, headers=headers, json=body)

    def stored() -> dict[str, Any]:
        return dict(client.get(url, headers=headers).json())

    # The value round-trips through JSON to the microsecond.
    assert stored()["updated_at"] == created["updated_at"]
    seen = [created["updated_at"]]
    confirmed = save(seen[-1], confirm_checked=True)
    assert confirmed.status_code == 200, confirmed.text
    seen.append(confirmed.json()["updated_at"])
    edited = save(seen[-1], tips=_text("Приходите утром"))
    assert edited.status_code == 200, edited.text
    seen.append(edited.json()["updated_at"])

    stale = save(seen[1], tips=_text("Приходите вечером"))
    near = datetime.fromisoformat(seen[-1]) + timedelta(microseconds=1)
    off_by_a_microsecond = save(near.isoformat(), tips=_text("Приходите вечером"))

    for response in (stale, off_by_a_microsecond):
        assert_error_response(response, status=409, error_code="PLACE_CHANGED")
    assert stored()["updated_at"] == seen[-1]
    assert stored()["tips"] == _text("Приходите утром")

    archived = client.post(f"{url}/archive", headers=headers, json=reason)
    seen.append(archived.json()["updated_at"])
    restored = client.post(f"{url}/restore", headers=headers, json=reason)
    seen.append(restored.json()["updated_at"])
    assert_error_response(save(seen[-3]), status=409, error_code="PLACE_CHANGED")
    assert len(set(seen)) == len(seen)
    assert seen == sorted(seen, key=datetime.fromisoformat)


def test_an_update_needs_the_updated_at_the_form_read(client: TestClient) -> None:
    _, headers = _staff(client, "moderator")
    created = client.post("/v1/admin/places", headers=headers, json=_body()).json()

    for body in (_body(), _body(expected_updated_at="2026-12-01T10:00:00")):
        response = client.put(f"/v1/admin/places/{created['place_id']}", headers=headers, json=body)
        assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
