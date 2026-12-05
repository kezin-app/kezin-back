"""`GET /v1/admin/blocks` through the real app, the migrated tables and the real audits service
(story 12-6; blocks.admin.yaml; BRQ-13 S3 step 2, R7; BRQ-11 R6, 4.7)."""

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.outbox.models import OutboxEventModel
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditAccessEntryModel
from app.modules.blocks.infrastructure.persistence.sqlalchemy_models import BlockModel
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
    run_db_operation,
)

pytestmark = pytest.mark.integration

BLOCKS = "/v1/admin/blocks"
BASE = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def client(integration_client: TestClient) -> Generator[TestClient]:
    yield integration_client


def _staff_headers(client: TestClient, role: str = "support") -> dict[str, str]:
    response = Staff(role).sign_in(client)
    assert response.status_code == 200, response.text
    return auth_headers(response.json()["access_token"])


def _users(client: TestClient, settings: Any, count: int) -> list[AuthenticatedUser]:
    return [create_authenticated_user(client, settings) for _ in range(count)]


def _seed_block(blocker: UUID, blocked: UUID, *, days: int = 0) -> None:
    async def operation(session: Any) -> None:
        session.add(
            BlockModel(
                blocker_id=blocker, blocked_id=blocked, created_at=BASE + timedelta(days=days)
            )
        )
        await session.commit()

    run_db_operation(operation)


def _access_entries(user_id: UUID) -> list[AuditAccessEntryModel]:
    async def read(session: Any) -> list[AuditAccessEntryModel]:
        statement = select(AuditAccessEntryModel).where(AuditAccessEntryModel.object_id == user_id)
        return list((await session.execute(statement)).scalars())

    return run_db_operation(read)


def _outbox_count() -> int:
    async def read(session: Any) -> int:
        return len(list((await session.execute(select(OutboxEventModel.outbox_id))).scalars()))

    return run_db_operation(read)


def _pairs(response: Any) -> list[tuple[str, str]]:
    assert response.status_code == 200, response.text
    return [
        (item["blocker"]["user_id"], item["blocked"]["user_id"])
        for item in response.json()["items"]
    ]


def test_by_and_against_list_both_parties_and_log_the_access(
    client: TestClient, integration_settings: Any
) -> None:
    user, old, new, other = _users(client, integration_settings, 4)
    _seed_block(user.id, old.id, days=0)
    _seed_block(user.id, new.id, days=2)
    _seed_block(other.id, user.id, days=1)
    _seed_block(other.id, old.id, days=1)  # not about the user
    headers = _staff_headers(client, "moderator")
    outbox_before = _outbox_count()

    by = client.get(BLOCKS, headers=headers, params={"user_id": str(user.id), "direction": "by"})
    against = client.get(
        BLOCKS, headers=headers, params={"user_id": str(user.id), "direction": "against"}
    )

    assert_matches_contract_schema(by.json(), "AdminBlockPageResponse")
    assert _pairs(by) == [(str(user.id), str(new.id)), (str(user.id), str(old.id))]
    assert by.json()["pagination"]["total_items"] == 2
    assert _pairs(against) == [(str(other.id), str(user.id))]
    assert against.json()["pagination"]["total_items"] == 1
    entries = _access_entries(user.id)
    assert sorted(
        (entry.access_kind, entry.object_type, entry.details["direction"]) for entry in entries
    ) == [("blocks_view", "user", "against"), ("blocks_view", "user", "by")]
    assert _outbox_count() == outbox_before  # neither party is told


def test_ascending_order_and_pages(client: TestClient, integration_settings: Any) -> None:
    user, first, second, third = _users(client, integration_settings, 4)
    for days, target in enumerate((first, second, third)):
        _seed_block(user.id, target.id, days=days)

    response = client.get(
        BLOCKS,
        headers=_staff_headers(client),
        params={
            "user_id": str(user.id),
            "direction": "by",
            "sorting_method": "asc",
            "limit": 2,
            "page_number": 2,
        },
    )

    assert _pairs(response) == [(str(user.id), str(third.id))]
    assert response.json()["pagination"]["total_items"] == 3


@pytest.mark.parametrize("role", ["super_admin", "admin", "moderator", "support"])
def test_every_staff_role_may_read(client: TestClient, role: str) -> None:
    response = client.get(
        BLOCKS,
        headers=_staff_headers(client, role),
        params={"user_id": "00000000-0000-0000-0000-000000000001", "direction": "against"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["items"] == []


def test_an_unknown_sort_key_is_refused(client: TestClient) -> None:
    response = client.get(
        BLOCKS,
        headers=_staff_headers(client),
        params={
            "user_id": "00000000-0000-0000-0000-000000000001",
            "direction": "by",
            "sort_key": "name",
        },
    )

    assert_error_response(response, status=422, error_code="INVALID_SORT_KEY")


def test_a_user_token_is_refused(client: TestClient, integration_settings: Any) -> None:
    (user,) = _users(client, integration_settings, 1)

    response = client.get(
        BLOCKS,
        headers=auth_headers(user.access_token),
        params={"user_id": str(user.id), "direction": "by"},
    )

    assert response.status_code in (401, 403)


def test_staff_cannot_create_or_remove_blocks(client: TestClient) -> None:
    headers = _staff_headers(client)

    assert client.post(BLOCKS, headers=headers, json={}).status_code == 405
    assert client.delete(f"{BLOCKS}/x", headers=headers).status_code in (404, 405)
