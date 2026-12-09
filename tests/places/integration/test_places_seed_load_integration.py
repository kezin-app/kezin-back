"""The committed `seed/places/places.json` loads through `admin_places_create_place` on the
migrated schema: every place is accepted and gets its district from its point."""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from tests.auth.staff_harness import Staff
from tests.factories.places import CITY_ID
from tests.integration_helpers import auth_headers
from tests.sms_sign_in import discard_sms, restore_sms
from tool.local.seed_places import load_places, place_body, texts_body, texts_differ

pytestmark = pytest.mark.integration


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    restore_sms(integration_client.app)


def test_every_seed_place_is_created_through_the_admin_api(client: TestClient) -> None:
    sign_in = Staff("moderator").sign_in(client)
    assert sign_in.status_code == 200
    headers = auth_headers(sign_in.json()["access_token"])
    categories = client.get("/v1/catalogs/categories?limit=100").json()["items"]
    category_ids = {item["slug"]: item["id"] for item in categories}
    places = load_places()

    districts: dict[str, str | None] = {}
    for place in places:
        response = client.post(
            "/v1/admin/places",
            json=place_body(place, str(CITY_ID), category_ids),
            headers=headers,
        )
        assert response.status_code == 201, (place["slug"], response.text)
        district = response.json()["district"]
        districts[place["slug"]] = district["name"] if district else None

    assert districts["national-library"] is not None
    assert districts["central-park"] is not None
    assert districts["big-almaty-lake"] is not None
    listed = client.get("/v1/admin/places?limit=100", headers=headers).json()
    assert listed["pagination"]["total_items"] == len(places)


def test_a_text_update_fills_the_languages_of_a_place_loaded_with_russian_only(
    client: TestClient,
) -> None:
    sign_in = Staff("moderator").sign_in(client)
    headers = auth_headers(sign_in.json()["access_token"])
    categories = client.get("/v1/catalogs/categories?limit=100").json()["items"]
    category_ids = {item["slug"]: item["id"] for item in categories}
    place = next(item for item in load_places() if item["slug"] == "kok-zhailau")
    russian_only = place_body(place, str(CITY_ID), category_ids)
    for text in (
        russian_only["short_description"],
        russian_only["how_to_get"],
        russian_only["access"]["entry_text"],
    ):
        text.update(kk=None, en=None)
    created = client.post("/v1/admin/places", json=russian_only, headers=headers)
    assert created.status_code == 201, created.text
    stored = created.json()

    body = texts_body(place, stored)
    assert texts_differ(body, stored)
    updated = client.put(f"/v1/admin/places/{stored['place_id']}", json=body, headers=headers)

    assert updated.status_code == 200, updated.text
    result = updated.json()
    assert result["short_description"] == place["short_description"]
    assert result["how_to_get"] == place["how_to_get"]
    assert result["access"]["entry_text"] == place["access"]["entry_text"]
    assert result["categories"] == stored["categories"]
    assert not texts_differ(texts_body(place, result), result)
