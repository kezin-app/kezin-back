"""`POST /v1/blocks` through the real app, the migrated tables and the outbox (story 12-3):
201 and 200, one event per pair even for concurrent requests, the refusals and the
PersonRef response (BRQ-11 S3, R6, A4, A13, 4.2; BRQ-09 S3; Decision D-22)."""

import asyncio
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.common.authorization.enums import UserRole
from app.core.outbox.models import OutboxEventModel
from app.modules.blocks.infrastructure.persistence.sqlalchemy_models import BlockModel
from app.modules.users.domain.enums import UserStatus
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
    run_db_operation,
    set_user_role_and_status,
)

pytestmark = pytest.mark.integration

BLOCKS = "/v1/blocks"


def _post(client: TestClient, user: AuthenticatedUser, target: UUID | str) -> Any:
    return client.post(
        BLOCKS, json={"user_id": str(target)}, headers=auth_headers(user.access_token)
    )


def _rows() -> list[Any]:
    async def operation(session: Any) -> list[Any]:
        return list((await session.execute(select(BlockModel))).scalars())

    return run_db_operation(operation)


def _events(name: str = "blocks.block.created") -> list[Any]:
    async def operation(session: Any) -> list[Any]:
        return list(
            (
                await session.execute(select(OutboxEventModel).where(OutboxEventModel.name == name))
            ).scalars()
        )

    return run_db_operation(operation)


def _people(client: TestClient, settings: Any) -> tuple[AuthenticatedUser, AuthenticatedUser]:
    return (
        create_authenticated_user(client, settings),
        create_authenticated_user(client, settings),
    )


def test_blocking_a_user_answers_201_with_the_person_and_writes_one_event(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me, target = _people(integration_client, integration_settings)

    response = _post(integration_client, me, target.id)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["blocked_user"]["user_id"] == str(target.id)
    assert body["blocked_user"]["display_name"] == "Seed User"
    assert body["blocked_user"]["is_deleted"] is False
    assert_matches_contract_schema(body, "BlockResponse")
    rows = _rows()
    assert [(row.blocker_id, row.blocked_id) for row in rows] == [(me.id, target.id)]
    events = _events()
    assert len(events) == 1
    assert events[0].payload["blocker_id"] == str(me.id)
    assert events[0].payload["blocked_id"] == str(target.id)
    assert events[0].version == 1
    assert events[0].aggregate_id == rows[0].id


def test_blocking_again_answers_200_with_the_same_block_and_no_second_event(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me, target = _people(integration_client, integration_settings)

    first = _post(integration_client, me, target.id)
    second = _post(integration_client, me, target.id)

    assert (first.status_code, second.status_code) == (201, 200)
    assert second.json()["created_at"] == first.json()["created_at"]
    assert len(_rows()) == 1
    assert len(_events()) == 1


def test_the_reverse_pair_is_a_separate_block(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me, other = _people(integration_client, integration_settings)

    assert _post(integration_client, me, other.id).status_code == 201
    assert _post(integration_client, other, me.id).status_code == 201
    assert len(_rows()) == 2


def test_concurrent_requests_for_one_pair_give_one_created_one_existing_and_one_event(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me, target = _people(integration_client, integration_settings)

    async def fire() -> list[int]:
        loop = asyncio.get_running_loop()
        results = await asyncio.gather(
            *(
                loop.run_in_executor(None, lambda: _post(integration_client, me, target.id))
                for _ in range(2)
            )
        )
        return sorted(result.status_code for result in results)

    assert asyncio.run(fire()) == [200, 201]
    assert len(_rows()) == 1
    assert len(_events()) == 1


def test_a_banned_target_can_be_blocked(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me, target = _people(integration_client, integration_settings)
    set_user_role_and_status(
        integration_client, target.id, role=UserRole.USER, status=UserStatus.BANNED
    )

    assert _post(integration_client, me, target.id).status_code == 201


@pytest.mark.parametrize("status", [UserStatus.DELETED, UserStatus.DELETION_REQUESTED])
def test_a_deleted_or_deletion_pending_target_is_not_found(
    integration_client: TestClient, integration_settings: Any, status: UserStatus
) -> None:
    me, target = _people(integration_client, integration_settings)
    set_user_role_and_status(integration_client, target.id, role=UserRole.USER, status=status)

    response = _post(integration_client, me, target.id)

    assert_error_response(response, status=404, error_code="BLOCK_TARGET_NOT_FOUND")
    assert _rows() == [] and _events() == []


def test_an_unknown_target_is_not_found(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me = create_authenticated_user(integration_client, integration_settings)

    response = _post(integration_client, me, uuid4())

    assert_error_response(response, status=404, error_code="BLOCK_TARGET_NOT_FOUND")


def test_blocking_yourself_is_refused(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me = create_authenticated_user(integration_client, integration_settings)

    response = _post(integration_client, me, me.id)

    assert_error_response(response, status=422, error_code="CANNOT_BLOCK_SELF")


@pytest.mark.parametrize("role", [UserRole.MODERATOR, UserRole.ADMIN, UserRole.SUPPORT])
def test_a_staff_target_is_not_allowed(
    integration_client: TestClient, integration_settings: Any, role: UserRole
) -> None:
    me, target = _people(integration_client, integration_settings)
    set_user_role_and_status(integration_client, target.id, role=role, status=UserStatus.ACTIVE)

    response = _post(integration_client, me, target.id)

    assert_error_response(response, status=403, error_code="BLOCK_TARGET_NOT_ALLOWED")
    assert _rows() == []


def test_a_guest_and_a_malformed_body_are_refused(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me = create_authenticated_user(integration_client, integration_settings)

    assert integration_client.post(BLOCKS, json={"user_id": str(uuid4())}).status_code == 401
    assert_error_response(
        _post(integration_client, me, "not-a-uuid"), status=422, error_code="VALIDATION_FAILED"
    )
    assert_error_response(
        integration_client.post(BLOCKS, json={}, headers=auth_headers(me.access_token)),
        status=422,
        error_code="VALIDATION_FAILED",
    )


def test_no_notification_or_extra_event_is_written(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me, target = _people(integration_client, integration_settings)

    _post(integration_client, me, target.id)

    async def names(session: Any) -> list[str]:
        rows = await session.execute(
            select(OutboxEventModel.name).where(OutboxEventModel.name.like("blocks.%"))
        )
        return list(rows.scalars())

    assert run_db_operation(names) == ["blocks.block.created"]
