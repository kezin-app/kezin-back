"""The age-review queue and its decision against the stack (admin foundation story 13-7;
BRQ-01 A14, AC10, R10; BRQ-13 R6; Decision Q-USERS-1). The audit port is the real audits service."""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from app.modules.users.infrastructure.persistence.sqlalchemy_identity_flag_repository import (
    SqlAlchemyIdentityFlagRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAgeReviewModel,
    UserIdentityFlagModel,
)
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, run_db_operation

pytestmark = pytest.mark.integration

REVIEWS = "/v1/admin/age-reviews"


def _headers(client: TestClient, role: str) -> tuple[Staff, dict[str, str]]:
    staff = Staff(role)
    response = staff.sign_in(client)
    assert response.status_code == 200
    return staff, auth_headers(response.json()["access_token"])


def _seed_review(
    *, status: str = "open", created_at: datetime | None = None, identity_hash: str | None = None
) -> tuple[UUID, UUID, str]:
    flag_id, review_id = uuid4(), uuid4()
    identity = identity_hash or uuid4().hex + uuid4().hex

    async def command(session: Any) -> None:
        session.add(
            UserIdentityFlagModel(
                id=flag_id,
                identity_hash=identity,
                reason="under_age_registration",
                flagged_until=datetime.now(UTC) + timedelta(days=20),
                first_date_of_birth=date(2012, 5, 1),
                created_at=datetime.now(UTC) - timedelta(days=10),
            )
        )
        await session.flush()
        session.add(
            UserAgeReviewModel(
                id=review_id,
                flag_id=flag_id,
                identity_hash=identity,
                attempted_date_of_birth=date(1990, 5, 1),
                status=status,
                created_at=created_at or datetime.now(UTC),
            )
        )
        await session.commit()

    run_db_operation(command)
    return review_id, flag_id, identity


def _stored_review(review_id: UUID) -> UserAgeReviewModel:
    async def read(session: Any) -> UserAgeReviewModel:
        return (
            await session.execute(
                select(UserAgeReviewModel)
                .where(UserAgeReviewModel.id == review_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()

    return run_db_operation(read)


def _active_flag(identity_hash: str) -> Any:
    async def read(session: Any) -> Any:
        return await SqlAlchemyIdentityFlagRepository(session).get_active_flag(
            identity_hash, datetime.now(UTC)
        )

    return run_db_operation(read)


def _decision_entries() -> list[AuditActionEntryModel]:
    async def read(session: Any) -> list[AuditActionEntryModel]:
        result = await session.execute(
            select(AuditActionEntryModel).where(
                AuditActionEntryModel.action == "users.age_review.decided"
            )
        )
        return list(result.scalars())

    return run_db_operation(read)


def _decide(client: TestClient, headers: dict[str, str], review_id: UUID, decision: str) -> Any:
    return client.post(
        f"{REVIEWS}/{review_id}/decision",
        headers=headers,
        json={"decision": decision, "note": "Checked with the person"},
    )


def test_the_queue_lists_the_reviews_with_the_flag_dates_for_every_staff_role(
    integration_client: TestClient,
) -> None:
    now = datetime.now(UTC)
    older, _, _ = _seed_review(created_at=now - timedelta(days=2))
    newer, _, _ = _seed_review(created_at=now - timedelta(days=1))
    _seed_review(status="refused", created_at=now)

    for role in ("support", "moderator", "admin", "super_admin"):
        _, headers = _headers(integration_client, role)
        response = integration_client.get(REVIEWS, headers=headers, params={"status": "open"})

        assert response.status_code == 200, response.text
        body = response.json()
        assert_matches_contract_schema(body, "AdminAgeReviewPageResponse")
        assert [item["review_id"] for item in body["items"]] == [str(newer), str(older)]
        first = body["items"][0]
        assert (first["first_date_of_birth"], first["attempted_date_of_birth"]) == (
            "2012-05-01",
            "1990-05-01",
        )
        assert first["decided_by"] is None
        assert body["pagination"]["total_items"] == 2


def test_the_queue_without_a_filter_lists_every_status_and_refuses_another_sort_key(
    integration_client: TestClient,
) -> None:
    _seed_review()
    _seed_review(status="allowed")
    _, headers = _headers(integration_client, "moderator")

    listed = integration_client.get(REVIEWS, headers=headers)
    refused = integration_client.get(REVIEWS, headers=headers, params={"sort_key": "status"})

    assert listed.json()["pagination"]["total_items"] == 2
    assert_error_response(refused, status=422, error_code="INVALID_SORT_KEY")


def test_a_refusal_keeps_the_flag_and_is_audited(integration_client: TestClient) -> None:
    review_id, _, identity = _seed_review()
    staff, headers = _headers(integration_client, "moderator")

    response = _decide(integration_client, headers, review_id, "refused")

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminAgeReview")
    assert (body["status"], body["decision_note"]) == ("refused", "Checked with the person")
    assert body["decided_by"] == {
        "user_id": str(staff.user_id),
        "display_name": "Anna Admin",
        "role": "moderator",
    }
    stored = _stored_review(review_id)
    assert (stored.status, stored.decided_by) == ("refused", staff.user_id)
    assert _active_flag(identity) is not None
    [entry] = _decision_entries()
    assert (entry.actor_id, entry.object_id, entry.reason) == (
        staff.user_id,
        review_id,
        "Checked with the person",
    )


def test_allowing_lifts_the_flag_so_the_person_may_register(
    integration_client: TestClient,
) -> None:
    review_id, flag_id, identity = _seed_review()
    assert _active_flag(identity) is not None
    _, headers = _headers(integration_client, "admin")

    response = _decide(integration_client, headers, review_id, "allowed")

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "allowed"
    assert _active_flag(identity) is None
    stored = _stored_review(review_id)
    assert (stored.status, stored.decision_note) == ("allowed", "Checked with the person")
    assert stored.decided_at is not None


def test_a_second_decision_is_a_conflict_and_changes_nothing(
    integration_client: TestClient,
) -> None:
    review_id, _, identity = _seed_review()
    _, headers = _headers(integration_client, "moderator")
    assert _decide(integration_client, headers, review_id, "refused").status_code == 200

    again = _decide(integration_client, headers, review_id, "allowed")

    assert_error_response(again, status=409, error_code="ADMIN_AGE_REVIEW_ALREADY_DECIDED")
    assert _stored_review(review_id).status == "refused"
    assert _active_flag(identity) is not None
    assert len(_decision_entries()) == 1


def test_an_unknown_review_is_not_found(integration_client: TestClient) -> None:
    _, headers = _headers(integration_client, "moderator")

    response = _decide(integration_client, headers, uuid4(), "refused")

    assert_error_response(response, status=404, error_code="ADMIN_AGE_REVIEW_NOT_FOUND")


def test_support_reads_the_queue_but_cannot_decide(integration_client: TestClient) -> None:
    review_id, _, _ = _seed_review()
    _, headers = _headers(integration_client, "support")

    response = _decide(integration_client, headers, review_id, "allowed")

    assert_error_response(response, status=403, error_code="FORBIDDEN")
    assert _stored_review(review_id).status == "open"


@pytest.mark.parametrize(
    "body",
    [
        {"decision": "maybe", "note": "Checked with the person"},
        {"decision": "allowed", "note": "no"},
    ],
)
def test_the_decision_and_the_note_are_validated(
    integration_client: TestClient, body: dict[str, str]
) -> None:
    review_id, _, _ = _seed_review()
    _, headers = _headers(integration_client, "moderator")

    response = integration_client.post(
        f"{REVIEWS}/{review_id}/decision", headers=headers, json=body
    )

    assert response.status_code == 422
    assert _stored_review(review_id).status == "open"
