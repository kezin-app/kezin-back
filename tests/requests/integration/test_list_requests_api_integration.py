"""`requests_list_requests` and `requests_get_summary` through the real app and database
(BRQ-02 S8.1, S8.2, A17, R13, AC14; BRQ-05 R15, AC2)."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.contract_bodies import assert_matches_contract_schema
from tests.geo.integration.geo_support import headers_for, new_user
from tests.invitations.integration.support import assert_code
from tests.requests.integration.support import days_ago, seed_request

pytestmark = pytest.mark.integration


def test_the_list_shows_only_the_callers_rows_by_group_type_and_retention(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me, other = (
        new_user(integration_client, integration_settings),
        new_user(integration_client, integration_settings),
    )
    headers = headers_for(me)
    active_old = seed_request(me.id, created_at=days_ago(3), updated_at=days_ago(1))
    active_new = seed_request(
        me.id,
        type="report",
        status_detail="received",
        subject_kind="case",
        subject_event_title=None,
        case_number="KZ-2026-000123",
        report_target_type="message",
        report_category="r11",
        created_at=days_ago(1),
        updated_at=days_ago(3),
    )
    export = seed_request(
        me.id,
        type="export",
        status="done",
        status_detail="ready",
        subject_kind="account",
        subject_event_title=None,
        completed_at=days_ago(2),
        created_at=days_ago(2),
    )
    seed_request(me.id, status="cancelled", status_detail="cancelled", completed_at=days_ago(400))
    seed_request(other.id)

    everything = integration_client.get("/v1/requests", headers=headers)
    active = integration_client.get("/v1/requests", params={"group": "active"}, headers=headers)
    completed = integration_client.get(
        "/v1/requests", params={"group": "completed"}, headers=headers
    )
    exports = integration_client.get("/v1/requests", params={"type": "export"}, headers=headers)
    by_update = integration_client.get(
        "/v1/requests", params={"sort_key": "updated_at", "sorting_method": "asc"}, headers=headers
    )

    ids = lambda response: [item["request_id"] for item in response.json()["items"]]  # noqa: E731
    assert everything.status_code == 200, everything.text
    assert_matches_contract_schema(everything.json(), "RequestPageResponse")
    assert ids(everything) == [str(active_new), str(export), str(active_old)]
    assert ids(active) == [str(active_new), str(active_old)]
    assert ids(completed) == [str(export)]
    assert ids(exports) == [str(export)]
    assert ids(by_update) == [str(active_new), str(active_old), str(export)]
    items = {item["request_id"]: item for item in everything.json()["items"]}
    assert items[str(active_new)]["subject"] == {
        "kind": "case",
        "label": "KZ-2026-000123",
        "event_id": None,
        "case_number": "KZ-2026-000123",
        "target_type": "message",
        "category": {"code": "r11", "label": "Spam"},
    }
    assert items[str(export)]["subject"]["label"] == "Account"
    assert items[str(active_old)]["subject"]["label"] == "Board games night"


def test_an_empty_list_is_ok_the_summary_counts_active_and_bad_input_is_refused(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me = new_user(integration_client, integration_settings)
    headers = headers_for(me)

    empty = integration_client.get("/v1/requests", headers=headers)
    assert empty.status_code == 200 and empty.json()["items"] == []
    assert integration_client.get("/v1/requests/summary", headers=headers).json() == {
        "active_count": 0
    }
    seed_request(me.id)
    seed_request(me.id, status="done", status_detail="answered", type="report", subject_kind="case")
    assert integration_client.get("/v1/requests/summary", headers=headers).json() == {
        "active_count": 1
    }
    assert_code(
        integration_client.get("/v1/requests", params={"sort_key": "status"}, headers=headers),
        422,
        "INVALID_SORT_KEY",
    )
    assert (
        integration_client.get("/v1/requests", params={"group": "x"}, headers=headers).status_code
        == 422
    )
    assert integration_client.get("/v1/requests").status_code == 401
    assert integration_client.get("/v1/requests/summary").status_code == 401
