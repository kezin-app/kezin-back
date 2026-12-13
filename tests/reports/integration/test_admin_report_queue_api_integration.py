"""The staff queue, case search and reply templates over HTTP and PostgreSQL (story 10-15)."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.modules.reports.infrastructure.persistence.sqlalchemy_models import (
    ReportCaseGroupModel,
    ReportTargetSnapshotModel,
)
from tests.auth.staff_harness import Staff
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, run_db_operation
from tests.reports.integration.reports_support import seed_case

pytestmark = pytest.mark.integration

QUEUE = "/v1/admin/reports/queue"
CASES = "/v1/admin/reports/cases"
TEMPLATES = "/v1/admin/reports/reply-templates"


def _headers(client: TestClient, staff: Staff) -> dict[str, str]:
    response = staff.sign_in(client)
    assert response.status_code == 200
    return auth_headers(response.json()["access_token"])


def _group(kind: str, subject_user_id: UUID, due_at: datetime) -> UUID:
    group_id = uuid4()

    async def insert(session):  # type: ignore[no-untyped-def]
        session.add(
            ReportCaseGroupModel(
                id=group_id,
                kind=kind,
                target_type="user" if kind == "target" else None,
                target_id=subject_user_id if kind == "target" else None,
                subject_user_id=subject_user_id,
                nearest_due_at=due_at,
            )
        )
        await session.commit()

    run_db_operation(insert)
    return group_id


def test_queue_shows_one_item_per_group_and_orders_by_the_nearest_legal_deadline(
    integration_client: TestClient,
) -> None:
    now = datetime.now(UTC)
    subject = uuid4()
    group_id = _group("target", subject, now)
    single = seed_case(reporter_user_id=uuid4(), created_at=now - timedelta(days=5), severity="s4")
    first = seed_case(
        reporter_user_id=uuid4(),
        target_owner_user_id=subject,
        created_at=now - timedelta(days=15),
        group_id=group_id,
        severity="s1",
    )
    seed_case(
        reporter_user_id=uuid4(),
        target_owner_user_id=subject,
        created_at=now - timedelta(days=2),
        group_id=group_id,
        severity="s3",
    )
    moderator = Staff("moderator")

    response = integration_client.get(
        QUEUE,
        params={"sort_key": "legal_due_at", "sorting_method": "asc", "limit": 100},
        headers=_headers(integration_client, moderator),
    )

    assert response.status_code == 200
    items = {(item["case_id"] or item["case_group_id"]): item for item in response.json()["items"]}
    group_item = items[str(group_id)]
    assert group_item["item_kind"] == "case_group"
    assert group_item["reports_count"] == 2
    assert group_item["severity"] == "s1"
    assert group_item["case_number"] is None
    assert items[str(single)]["item_kind"] == "case"
    order = [item["case_id"] or item["case_group_id"] for item in response.json()["items"]]
    assert order.index(str(group_id)) < order.index(str(single))
    member = integration_client.get(
        CASES,
        params={"case_group_id": str(group_id)},
        headers=_headers(integration_client, moderator),
    )
    assert member.status_code == 200
    assert member.json()["pagination"]["total_items"] == 2
    assert str(first) in {item["case_id"] for item in member.json()["items"]}


def test_queue_filters_and_rejects_an_unknown_sort_key(integration_client: TestClient) -> None:
    case_id = seed_case(
        reporter_user_id=uuid4(), created_at=datetime.now(UTC) - timedelta(days=25), severity="s2"
    )
    support = Staff("support")
    headers = _headers(integration_client, support)

    overdue = integration_client.get(
        QUEUE, params={"overdue_only": "true", "severity": "s2", "limit": 100}, headers=headers
    )
    unknown = integration_client.get(QUEUE, params={"sort_key": "nope"}, headers=headers)

    assert case_id is not None
    assert str(case_id) in {item["case_id"] for item in overdue.json()["items"]}
    assert all(item["deadlines"]["is_overdue"] for item in overdue.json()["items"])
    assert_error_response(unknown, status=422, error_code="INVALID_SORT_KEY")


def test_reply_templates_are_localized_and_filtered_by_purpose(
    integration_client: TestClient,
) -> None:
    headers = _headers(integration_client, Staff("support"))

    reporter = integration_client.get(
        TEMPLATES,
        params={"purpose": "reporter_reply"},
        headers={**headers, "Accept-Language": "en"},
    )
    appeal = integration_client.get(TEMPLATES, params={"purpose": "appeal_reply"}, headers=headers)

    assert reporter.status_code == 200
    items = reporter.json()["items"]
    assert len(items) == 4
    assert {item["purpose"] for item in items} == {"reporter_reply"}
    assert {item["title"] for item in items} == {"Action taken", "No violation found"}
    assert {item["outcome"] for item in appeal.json()["items"]} == {"upheld", "rejected"}


@pytest.mark.parametrize(
    ("case_kind", "purpose", "count"),
    [
        ("report", "reporter_reply", 2),
        ("guest_complaint", "reporter_reply", 2),
        ("appeal", "appeal_reply", 2),
        ("event_review", None, 0),
        ("staff_report", "reporter_reply", 0),
    ],
)
def test_reply_templates_of_a_case_kind_are_the_ones_a_reply_accepts(
    integration_client: TestClient, case_kind: str, purpose: str | None, count: int
) -> None:
    params = {"case_kind": case_kind} | ({} if purpose is None else {"purpose": purpose})

    response = integration_client.get(
        TEMPLATES, params=params, headers=_headers(integration_client, Staff("support"))
    )

    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert len(items) == count
    assert len({item["outcome"] for item in items}) == count


def _review_snapshot(event_id: UUID, reasons: list[str]) -> UUID:
    snapshot_id = uuid4()

    async def insert(session):  # type: ignore[no-untyped-def]
        session.add(
            ReportTargetSnapshotModel(
                id=snapshot_id,
                target_type="event",
                target_id=event_id,
                title="Morning run",
                payload={"title": "Morning run", "review_round": 1, "reasons": reasons},
            )
        )
        await session.commit()

    run_db_operation(insert)
    return snapshot_id


def test_the_queue_shows_why_an_event_is_in_review(integration_client: TestClient) -> None:
    event_id = uuid4()
    review = seed_case(
        reporter_user_id=None,  # type: ignore[arg-type]
        kind="event_review",
        category=None,
        source="system",
        target_type="event",
        target_id=event_id,
        description=None,
        review_round=1,
        # An unknown stored value is left out instead of failing the whole queue.
        snapshot_id=_review_snapshot(event_id, ["two_person", "post_review_flagged", "gone"]),
    )
    report = seed_case(reporter_user_id=uuid4())

    response = integration_client.get(
        QUEUE, params={"limit": 100}, headers=_headers(integration_client, Staff("moderator"))
    )

    assert response.status_code == 200, response.text
    reasons = {item["case_id"]: item["review_reasons"] for item in response.json()["items"]}
    assert reasons[str(review)] == ["two_person", "post_review_flagged"]
    assert reasons[str(report)] == []
