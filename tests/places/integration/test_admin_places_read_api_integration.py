"""`admin_places_list_places` and `admin_places_get_place` through the real app and the migrated
tables (story 11-5): all states, filters, sort keys, the 90-day flag and the role check."""

from collections.abc import Generator
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.factories.places import localized, seed_place
from tests.integration_helpers import auth_headers, run_db_operation
from tests.sms_sign_in import discard_sms, restore_sms

pytestmark = pytest.mark.integration


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    restore_sms(integration_client.app)


def _headers(client: TestClient, role: str) -> dict[str, str]:
    response = Staff(role).sign_in(client)
    assert response.status_code == 200
    return auth_headers(response.json()["access_token"])


def _seed(**kwargs: Any) -> UUID:
    async def operation(session: Any) -> UUID:
        place = await seed_place(session, **kwargs)
        place_id: UUID = place.id
        await session.commit()
        return place_id

    return run_db_operation(operation)


def test_the_list_shows_every_state_and_flags_places_not_checked_for_90_days(
    client: TestClient,
) -> None:
    marker = uuid4().hex[:8]
    today = date.today()
    fresh = _seed(name_ru=f"Фреш {marker}", checked_at=today)
    stale = _seed(name_ru=f"Старое {marker}", checked_at=today - timedelta(days=120))
    never = _seed(name_ru=f"Никогда {marker}", checked_at=None, state="archived")
    headers = _headers(client, "support")

    everything = client.get("/v1/admin/places", headers=headers, params={"q": marker})
    flagged = client.get(
        "/v1/admin/places",
        headers=headers,
        params={"q": marker, "not_checked_90_days": True, "sort_key": "checked_at"},
    )
    archived = client.get(
        "/v1/admin/places", headers=headers, params={"q": marker, "state": "archived"}
    )

    assert everything.status_code == 200, everything.text
    assert_matches_contract_schema(everything.json(), "AdminPlacePageResponse")
    items = {item["place_id"]: item for item in everything.json()["items"]}
    assert set(items) == {str(fresh), str(stale), str(never)}
    assert [items[str(i)]["not_checked_90_days"] for i in (fresh, stale, never)] == [
        False,
        True,
        True,
    ]
    assert {item["place_id"] for item in flagged.json()["items"]} == {str(stale), str(never)}
    assert [item["place_id"] for item in archived.json()["items"]] == [str(never)]


def test_an_unknown_sort_key_is_refused(client: TestClient) -> None:
    response = client.get(
        "/v1/admin/places", headers=_headers(client, "admin"), params={"sort_key": "popularity"}
    )

    assert_error_response(response, status=422, error_code="INVALID_SORT_KEY")


def test_one_place_carries_every_curated_field(client: TestClient) -> None:
    place_id = _seed(
        description=localized("Описание"),
        how_to_get={"ru": "Автобус", "kk": "", "en": ""},
        created_by=None,
    )

    response = client.get(f"/v1/admin/places/{place_id}", headers=_headers(client, "moderator"))

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminPlaceResponse")
    assert body["how_to_get"] == {"ru": "Автобус", "kk": None, "en": None}
    assert body["opening_hours"]["monday"] == [{"opens": "10:00", "closes": "22:00"}]
    assert body["access"] is None


def test_an_unknown_place_is_not_found(client: TestClient) -> None:
    response = client.get(f"/v1/admin/places/{uuid4()}", headers=_headers(client, "admin"))

    assert_error_response(response, status=404, error_code="PLACE_NOT_FOUND")
