"""`BlocksBlockReader` over the migrated `block` table, in both directions, and the users public
profile against real blocks (story 12-2; BRQ-11 R6, AC7; BRQ-02 A1, AC2; blocks.md §1.1)."""

from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.modules.blocks.infrastructure.persistence.sqlalchemy_models import BlockModel
from app.modules.blocks.public.block_reader import BlocksBlockReader
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, create_authenticated_user, run_db_operation

pytestmark = pytest.mark.integration


def _people() -> tuple[UUID, UUID, UUID]:
    """Fresh ids per test: these tests do not reset the table."""
    return uuid4(), uuid4(), uuid4()


def _block(blocker: UUID, blocked: UUID) -> None:
    async def operation(session: Any) -> None:
        session.add(BlockModel(blocker_id=blocker, blocked_id=blocked))
        await session.commit()

    run_db_operation(operation)


def _read(call: Callable[[BlocksBlockReader], Any]) -> Any:
    async def operation(session: Any) -> Any:
        return await call(BlocksBlockReader(session))

    return run_db_operation(operation)


def test_has_blocked_is_one_directional() -> None:
    A, B, C = _people()
    _block(A, B)

    assert _read(lambda reader: reader.has_blocked(A, B)) is True
    assert _read(lambda reader: reader.has_blocked(B, A)) is False
    assert _read(lambda reader: reader.has_blocked(A, C)) is False


def test_has_blocked_batch_returns_only_the_pairs_that_exist() -> None:
    A, B, C = _people()
    _block(A, B)
    _block(C, A)

    pairs = _read(lambda reader: reader.has_blocked_batch([(A, B), (B, A), (C, A), (A, C)]))

    assert pairs == frozenset({(A, B), (C, A)})


def test_has_blocked_batch_of_nothing_is_empty() -> None:
    assert _read(lambda reader: reader.has_blocked_batch([])) == frozenset()


def test_get_blocker_ids_lists_who_blocked_the_user() -> None:
    A, B, C = _people()
    _block(A, B)
    _block(C, B)
    _block(B, A)

    assert _read(lambda reader: reader.get_blocker_ids(B)) == frozenset({A, C})
    assert _read(lambda reader: reader.get_blocker_ids(C)) == frozenset()


def test_get_blocked_ids_lists_whom_the_user_blocked() -> None:
    A, B, C = _people()
    _block(A, B)
    _block(A, C)
    _block(B, A)

    assert _read(lambda reader: reader.get_blocked_ids(A)) == frozenset({B, C})
    assert _read(lambda reader: reader.get_blocked_ids(C)) == frozenset()


def test_a_blocked_viewer_gets_profile_not_available_and_the_blocker_still_sees_the_profile(
    integration_client: TestClient, integration_settings: Any
) -> None:
    blocker = create_authenticated_user(integration_client, integration_settings)
    blocked = create_authenticated_user(integration_client, integration_settings)
    bystander = create_authenticated_user(integration_client, integration_settings)
    _block(blocker.id, blocked.id)

    def profile(viewer: Any, owner: Any) -> Any:
        return integration_client.get(
            f"/v1/users/{owner.id}", headers=auth_headers(viewer.access_token)
        )

    assert_error_response(profile(blocked, blocker), status=404, error_code="PROFILE_NOT_AVAILABLE")
    assert profile(blocker, blocked).status_code == 200
    assert profile(bystander, blocker).status_code == 200
