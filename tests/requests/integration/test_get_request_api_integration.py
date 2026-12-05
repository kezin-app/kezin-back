"""`requests_get_request` through the real app and database (BRQ-02 S8.4, A18, R13, AC15;
BRQ-05 S2.3, A7; BRQ-11 A8; BRQ-10 A10)."""

from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from tests.contract_bodies import assert_matches_contract_schema
from tests.geo.integration.geo_support import headers_for, new_user
from tests.invitations.integration.support import assert_code
from tests.requests.integration.support import NOW, days_ago, seed_request, seed_timeline

pytestmark = pytest.mark.integration


def test_the_owner_reads_a_rejected_join_request_with_a_localized_timeline_and_no_action(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me = new_user(integration_client, integration_settings)
    event_id = uuid4()
    request_id = seed_request(
        me.id,
        status="rejected",
        status_detail="expired",
        reason_code="event_started",
        subject_event_id=event_id,
        completed_at=days_ago(1),
    )
    seed_timeline(request_id, "pending", days_ago(3), None)
    seed_timeline(request_id, "expired", days_ago(1), "event_started")

    response = integration_client.get(f"/v1/requests/{request_id}", headers=headers_for(me, "en"))

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "RequestDetailResponse")
    assert [(e["status_detail"], e["note"]) for e in body["timeline"]] == [
        ("pending", None),
        ("expired", "Event started"),
    ]
    assert body["reason"] == "Event started" and body["actions"] == []
    assert body["refs"] == {
        "event_id": str(event_id),
        "participation_id": None,
        "export_id": None,
        "case_id": None,
        "decision_id": None,
    }
    russian = integration_client.get(f"/v1/requests/{request_id}", headers=headers_for(me, "ru"))
    assert russian.json()["reason"] == "Событие началось"


def test_a_pending_join_request_offers_cancel_and_a_report_shows_only_its_reply_outcome(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me = new_user(integration_client, integration_settings)
    headers = headers_for(me)
    pending = seed_request(me.id, subject_event_id=uuid4())
    case_id = uuid4()
    report = seed_request(
        me.id,
        type="report",
        status="done",
        status_detail="answered",
        subject_kind="case",
        subject_event_title=None,
        case_number="KZ-2026-000001",
        case_id=case_id,
        reply_outcome="action_taken",
        appeal_until=NOW + timedelta(days=10),
        completed_at=NOW,
    )
    decision = seed_request(
        me.id,
        type="moderation_decision",
        status="done",
        status_detail="applied",
        reply_outcome="action_taken",
        reason_code="r5_rule",
        appeal_until=NOW + timedelta(days=5),
        decision_id=uuid4(),
    )

    cancel = integration_client.get(f"/v1/requests/{pending}", headers=headers).json()
    answered = integration_client.get(f"/v1/requests/{report}", headers=headers).json()
    applied = integration_client.get(f"/v1/requests/{decision}", headers=headers).json()

    assert [a["kind"] for a in cancel["actions"]] == ["cancel_join_request"]
    assert cancel["refs"]["participation_id"] is None
    assert [a["kind"] for a in answered["actions"]] == ["open_reply", "appeal"]
    assert answered["reply_outcome"] == "action_taken" and answered["refs"]["case_id"] == str(
        case_id
    )
    assert applied["reply_outcome"] is None and applied["reason"] is None
    assert [a["kind"] for a in applied["actions"]] == ["appeal"]


def test_another_users_unknown_or_unauthenticated_request_is_not_found_or_refused(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me, other = (
        new_user(integration_client, integration_settings),
        new_user(integration_client, integration_settings),
    )
    theirs = seed_request(other.id)

    assert_code(
        integration_client.get(f"/v1/requests/{theirs}", headers=headers_for(me)),
        404,
        "REQUEST_NOT_FOUND",
    )
    assert_code(
        integration_client.get(f"/v1/requests/{uuid4()}", headers=headers_for(me)),
        404,
        "REQUEST_NOT_FOUND",
    )
    assert integration_client.get(f"/v1/requests/{theirs}").status_code == 401
    assert (
        integration_client.get("/v1/requests/not-a-uuid", headers=headers_for(me)).status_code
        == 422
    )
