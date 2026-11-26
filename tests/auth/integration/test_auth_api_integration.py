"""The template e-mail sign-in and device routes are retired (CAP-12): only the contract's auth
operations are served."""

import pytest
from fastapi.testclient import TestClient

from tests.error_contract import assert_error_response

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/v1/auth/login"),
        ("POST", "/v1/auth/verify-email"),
        ("PATCH", "/v1/auth/device/notifications"),
    ],
)
def test_template_auth_routes_are_not_served(
    integration_client: TestClient, method: str, path: str
) -> None:
    response = integration_client.request(method, path, json={})

    assert_error_response(response, status=404, error_code="ROUTE_NOT_FOUND")


def test_signing_out_every_session_by_deleting_the_list_is_not_served(
    integration_client: TestClient,
) -> None:
    response = integration_client.delete("/v1/auth/sessions")

    assert_error_response(response, status=405, error_code="METHOD_NOT_ALLOWED")
