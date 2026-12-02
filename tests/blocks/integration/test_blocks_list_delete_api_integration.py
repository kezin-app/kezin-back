"""`GET /v1/blocks` and `DELETE /v1/blocks/{blocked_user_id}` through the real app and the
migrated tables (story 12-4; BRQ-11 S3 step 2, R6; BRQ-09 S3 step 2, R4), and the repository
methods they rely on."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.outbox.models import OutboxEventModel
from app.modules.blocks.infrastructure.persistence.sqlalchemy_models import BlockModel
from app.modules.blocks.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyBlockRepository,
)
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
    run_db_operation,
)

pytestmark = pytest.mark.integration

BLOCKS = "/v1/blocks"
BASE = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)


def _seed_block(blocker: UUID, blocked: UUID, *, days: int = 0) -> None:
    async def operation(session: Any) -> None:
        session.add(
            BlockModel(
                blocker_id=blocker, blocked_id=blocked, created_at=BASE + timedelta(days=days)
            )
        )
        await session.commit()

    run_db_operation(operation)


def _get(client: TestClient, user: AuthenticatedUser, **params: Any) -> Any:
    return client.get(BLOCKS, params=params, headers=auth_headers(user.access_token))


def _delete(client: TestClient, user: AuthenticatedUser, target: UUID | str) -> Any:
    return client.delete(f"{BLOCKS}/{target}", headers=auth_headers(user.access_token))


def _users(client: TestClient, settings: Any, count: int) -> list[AuthenticatedUser]:
    return [create_authenticated_user(client, settings) for _ in range(count)]


def test_the_list_shows_only_the_callers_blocks_newest_first(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me, old, new, other = _users(integration_client, integration_settings, 4)
    _seed_block(me.id, old.id, days=0)
    _seed_block(me.id, new.id, days=2)
    _seed_block(other.id, me.id, days=1)  # a block of the caller by someone else
    _seed_block(other.id, old.id, days=1)

    response = _get(integration_client, me)

    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["blocked_user"]["user_id"] for item in body["items"]] == [
        str(new.id),
        str(old.id),
    ]
    assert body["pagination"]["total_items"] == 2
    assert_matches_contract_schema(body, "BlockEntryPageResponse")
    assert str(other.id) not in response.text


def test_ascending_order_and_pages(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me, first, second, third = _users(integration_client, integration_settings, 4)
    for days, person in enumerate((first, second, third)):
        _seed_block(me.id, person.id, days=days)

    page = _get(integration_client, me, sorting_method="asc", limit=2, page_number=2)

    assert [item["blocked_user"]["user_id"] for item in page.json()["items"]] == [str(third.id)]
    assert page.json()["pagination"]["total_pages"] == 2


def test_an_empty_list_and_an_unknown_sort_key(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me = create_authenticated_user(integration_client, integration_settings)

    assert _get(integration_client, me).json()["items"] == []
    assert_error_response(
        _get(integration_client, me, sort_key="name"), status=422, error_code="INVALID_SORT_KEY"
    )
    assert integration_client.get(BLOCKS).status_code == 401


def test_unblocking_deletes_the_row_and_emits_a_removed_event_once(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me, target = _users(integration_client, integration_settings, 2)
    _seed_block(me.id, target.id)

    response = _delete(integration_client, me, target.id)
    again = _delete(integration_client, me, target.id)

    assert response.status_code == 204 and response.content == b""
    assert_error_response(again, status=404, error_code="BLOCK_NOT_FOUND")

    async def state(session: Any) -> tuple[list[Any], list[Any]]:
        rows = list((await session.execute(select(BlockModel))).scalars())
        events = list(
            (
                await session.execute(
                    select(OutboxEventModel).where(OutboxEventModel.name == "blocks.block.removed")
                )
            ).scalars()
        )
        return rows, events

    rows, events = run_db_operation(state)
    assert rows == []
    assert len(events) == 1
    assert events[0].payload["reason"] == "unblocked"
    assert events[0].payload["blocker_id"] == str(me.id)
    assert events[0].payload["blocked_id"] == str(target.id)


def test_a_user_cannot_remove_a_block_made_by_someone_else(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me, blocker, target = _users(integration_client, integration_settings, 3)
    _seed_block(blocker.id, target.id)

    response = _delete(integration_client, me, target.id)

    assert_error_response(response, status=404, error_code="BLOCK_NOT_FOUND")
    assert len(_count_rows()) == 1


def test_a_malformed_id_is_a_validation_error(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me = create_authenticated_user(integration_client, integration_settings)

    assert_error_response(
        _delete(integration_client, me, "not-a-uuid"), status=422, error_code="VALIDATION_FAILED"
    )


def _count_rows() -> list[Any]:
    async def operation(session: Any) -> list[Any]:
        return list((await session.execute(select(BlockModel))).scalars())

    return run_db_operation(operation)


def test_repository_delete_list_and_count_work_per_blocker(
    integration_client: TestClient,
) -> None:
    blocker, other = uuid4(), uuid4()
    targets = [uuid4() for _ in range(3)]
    for days, target in enumerate(targets):
        _seed_block(blocker, target, days=days)
    _seed_block(other, targets[0], days=5)

    async def operation(session: Any) -> tuple[Any, ...]:
        repository = SqlAlchemyBlockRepository(session)
        newest = await repository.list_by_blocker(blocker, newest_first=True, offset=0, limit=2)
        oldest = await repository.list_by_blocker(blocker, newest_first=False, offset=1, limit=5)
        count = await repository.count_by_blocker(blocker)
        removed = await repository.delete(blocker, targets[0])
        missing = await repository.delete(blocker, targets[0])
        left = await repository.count_by_blocker(other)
        await session.commit()
        return newest, oldest, count, removed, missing, left

    newest, oldest, count, removed, missing, left = run_db_operation(operation)
    assert [row.blocked_id for row in newest] == [targets[2], targets[1]]
    assert [row.blocked_id for row in oldest] == [targets[1], targets[2]]
    assert count == 3
    assert removed is not None and removed.blocked_id == targets[0]
    assert missing is None
    assert left == 1
