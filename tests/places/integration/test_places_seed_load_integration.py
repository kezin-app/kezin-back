"""The committed `seed/places/places.json` loads through `admin_places_create_place` on the
migrated schema: every place is accepted and gets its district from its point."""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from tests.auth.staff_harness import Staff
from tests.factories.places import CITY_ID
from tests.integration_helpers import auth_headers
from tests.sms_sign_in import discard_sms, restore_sms
from tool.local.seed_places import load_places, place_body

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
