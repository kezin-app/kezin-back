"""Ending one session (story 2-3) on in-memory doubles."""

from dataclasses import replace
from datetime import timedelta
from uuid import UUID, uuid4

import pytest

from app.modules.auth.domain.exceptions import SessionNotFoundError
from tests.auth.session_world import NOW, World


def test_revoking_another_session_of_the_caller_names_the_current_session() -> None:
    world = World()
    other = world.sessions[1]

    world.revoke(other.id)

    row = world.row(other.id)
    assert row.revoke_reason == "revoked_by_user"
    assert row.revoked_by_session_id == world.current.id
    assert world.row(world.current.id).revoked_at is None
    (event,) = world.outbox.events
    assert event.payload["reason"] == "revoked_by_user"
    assert event.payload["revoked_by_session_id"] == world.current.id
    assert world.access_state.marked_revoked == [other.id]


def test_revoking_the_current_session_equals_sign_out_on_this_device() -> None:
    world = World()

    world.revoke(world.current.id)

    row = world.row(world.current.id)
    assert row.revoke_reason == "sign_out"
    assert row.revoked_by_session_id is None


@pytest.mark.parametrize("target", ["unknown", "foreign", "revoked", "expired", "staff"])
def test_revoking_a_session_that_is_not_an_active_one_of_the_caller_is_not_found(
    target: str,
) -> None:
    world = World()
    other = world.sessions[1]
    if target == "unknown":
        session_id = uuid4()
    elif target == "foreign":
        session_id = world.foreign.id
    elif target == "revoked":
        session_id = other.id
        world.repository.sessions[other.id] = replace(other, revoked_at=NOW - timedelta(hours=1))
    elif target == "expired":
        session_id = other.id
        world.repository.sessions[other.id] = replace(other, expires_at=NOW)
    else:
        session_id = other.id
        world.repository.sessions[other.id] = replace(other, kind="staff")

    with pytest.raises(SessionNotFoundError):
        world.revoke(session_id)

    assert world.row(world.foreign.id).revoked_at is None
    assert world.outbox.events == []
    assert world.unit_of_work.commits == 0
    assert world.unit_of_work.rollbacks == 1


def test_a_session_revoked_between_the_read_and_the_update_is_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = World()
    other = world.sessions[1]

    async def revoked_concurrently(*_args: object, **_kwargs: object) -> list[UUID]:
        return []

    monkeypatch.setattr(world.repository, "revoke_sessions", revoked_concurrently)

    with pytest.raises(SessionNotFoundError):
        world.revoke(other.id)

    assert world.outbox.events == []
    assert world.access_state.marked_revoked == []
    assert world.unit_of_work.commits == 0
    assert world.unit_of_work.rollbacks == 1
