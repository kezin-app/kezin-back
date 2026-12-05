"""Every app_configs admin operation refuses a request without a token (app_configs.admin.yaml)."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.integration

BASE = "/v1/admin/app-config"
REASON = "Synthetic reason"


@pytest.mark.parametrize(
    ("operation_id", "method", "path", "body"),
    [
        ("admin_app_configs_list_versions", "GET", "/versions", None),
        (
            "admin_app_configs_update_version",
            "PUT",
            "/versions/ios",
            {"latest_version": "1.0.0", "minimum_version": "1.0.0", "store_url": None},
        ),
        ("admin_app_configs_get_map_config", "GET", "/map", None),
        (
            "admin_app_configs_update_map_config",
            "PUT",
            "/map",
            {
                "tile_url_template": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                "attribution_text": "© OpenStreetMap contributors",
                "attribution_url": "https://www.openstreetmap.org/copyright",
                "min_zoom": 1,
                "max_zoom": 19,
                "default_center": {"lat": 43.2, "lng": 76.9},
            },
        ),
        ("admin_app_configs_list_parameters", "GET", "/parameters", None),
        (
            "admin_app_configs_update_parameter",
            "PUT",
            "/parameters/events.pilot_pre_review_enabled",
            {"bool_value": False, "int_value": None, "reason": REASON},
        ),
        ("admin_app_configs_list_calendar_days", "GET", "/working-calendar", None),
        (
            "admin_app_configs_update_calendar_day",
            "PUT",
            "/working-calendar/2026-03-09",
            {"is_working_day": True, "note": None},
        ),
        ("admin_app_configs_get_maintenance", "GET", "/maintenance", None),
        (
            "admin_app_configs_update_maintenance",
            "PUT",
            "/maintenance",
            {"starts_at": None, "ends_at": None, "reason": REASON},
        ),
    ],
)
def test_a_request_without_a_token_is_unauthorized(
    integration_client: TestClient,
    operation_id: str,
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> None:
    response = integration_client.request(method, f"{BASE}{path}", json=body)

    assert response.status_code == 401, (operation_id, response.text)
