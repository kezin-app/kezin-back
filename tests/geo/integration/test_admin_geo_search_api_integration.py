"""`GET /v1/admin/geo/search` (BRQ-13 S6): the staff address search through the real app, Redis
and staff sign-in; the provider is the fake gazetteer behind a recorder."""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from app.modules.geo.domain.rules.rate_limit import GEO_REQUEST_LIMIT
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.geo.integration.geo_support import headers_for, install_provider, new_user
from tests.integration_helpers import auth_headers
from tests.sms_sign_in import discard_sms, restore_sms

pytestmark = pytest.mark.integration

SEARCH = "/v1/admin/geo/search"
APP_SEARCH = "/v1/geo/search"


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    yield integration_client
    restore_sms(integration_client.app)


def _staff_headers(client: TestClient, role: str) -> dict[str, str]:
    response = Staff(role).sign_in(client)
    assert response.status_code == 200
    return {**auth_headers(response.json()["access_token"]), "Accept-Language": "en"}


@pytest.mark.parametrize("role", ["super_admin", "admin", "moderator"])
def test_a_place_editor_finds_an_address(client: TestClient, role: str) -> None:
    provider = install_provider(client)

    response = client.get(
        SEARCH, params={"q": "Abay", "limit": 10}, headers=_staff_headers(client, role)
    )

    assert response.status_code == 200, response.text
    assert_matches_contract_schema(response.json(), "GeoAddressResultPageResponse")
    assert response.json()["items"]
    # The text, the language, the default city's bbox and the limit: no staff data (BRQ-14 R7).
    assert provider.searches == [("Abay", "en", (76.742048, 43.032843, 77.166726, 43.403766), 10)]


def test_support_is_forbidden(client: TestClient) -> None:
    provider = install_provider(client)

    response = client.get(SEARCH, params={"q": "Abay"}, headers=_staff_headers(client, "support"))

    assert_error_response(response, status=403, error_code="FORBIDDEN")
    assert provider.searches == []


def test_no_token_and_an_app_user_token_are_refused(
    client: TestClient, integration_settings: object
) -> None:
    anonymous = client.get(SEARCH, params={"q": "Abay"})
    app_user = client.get(
        SEARCH,
        params={"q": "Abay"},
        headers=headers_for(new_user(client, integration_settings)),
    )

    assert_error_response(anonymous, status=401, error_code="INVALID_TOKEN")
    assert app_user.status_code in (401, 403), app_user.text


def test_a_staff_token_stays_refused_by_the_app_search(client: TestClient) -> None:
    response = client.get(APP_SEARCH, params={"q": "Abay"}, headers=_staff_headers(client, "admin"))

    assert response.status_code in (401, 403), response.text


def test_a_provider_failure_is_map_unavailable(client: TestClient) -> None:
    install_provider(client, fail=True)

    response = client.get(SEARCH, params={"q": "Abay"}, headers=_staff_headers(client, "moderator"))

    assert_error_response(response, status=503, error_code="MAP_PROVIDER_UNAVAILABLE")


def test_the_limit_is_counted_per_staff_account(client: TestClient) -> None:
    install_provider(client)
    first = _staff_headers(client, "admin")
    second = _staff_headers(client, "moderator")

    allowed = [
        client.get(SEARCH, params={"q": "Abay"}, headers=first).status_code
        for _ in range(GEO_REQUEST_LIMIT)
    ]

    assert allowed == [200] * GEO_REQUEST_LIMIT
    assert_error_response(
        client.get(SEARCH, params={"q": "Abay"}, headers=first),
        status=429,
        error_code="RATE_LIMITED",
    )
    assert client.get(SEARCH, params={"q": "Abay"}, headers=second).status_code == 200
