"""Sign-out (story 2-3) on in-memory doubles."""

from dataclasses import replace
from datetime import timedelta

import pytest

from tests.auth.fakes import UnitOfWorkSpy
from tests.auth.session_world import NOW, World


def test_sign_out_on_this_device_revokes_only_the_current_session() -> None:
    world = World()

    world.sign_out("this_device")

    current = world.row(world.current.id)
    assert current.revoked_at == NOW
    assert current.revoke_reason == "sign_out"
    assert current.revoked_by_session_id is None
    assert world.row(world.sessions[1].id).revoked_at is None
    (event,) = world.outbox.events
    assert event.name == "auth.session.revoked"
    assert event.payload == {
        "user_id": world.user_id,
        "session_id": world.current.id,
        "revoked_by_session_id": None,
        "reason": "sign_out",
        "at": NOW,
    }
    assert world.access_state.marked_revoked == [world.current.id]
    assert world.unit_of_work.commits == 1


def test_sign_out_on_all_devices_revokes_every_session_of_the_user_with_one_event_each() -> None:
    world = World(sessions_of_user=3)

    world.sign_out("all_devices")

    own_ids = sorted(session.id for session in world.sessions)
    for session_id in own_ids:
        row = world.row(session_id)
        assert row.revoke_reason == "sign_out"
        assert row.revoked_by_session_id == world.current.id
    assert world.row(world.foreign.id).revoked_at is None
    assert [event.payload["session_id"] for event in world.outbox.events] == own_ids
    assert {event.payload["revoked_by_session_id"] for event in world.outbox.events} == {
        world.current.id
    }
    assert world.access_state.marked_revoked == own_ids
    assert world.repository.locked_users == [world.user_id]


def test_sign_out_on_all_devices_skips_sessions_revoked_before() -> None:
    world = World(sessions_of_user=2)
    revoked_id = world.sessions[1].id
    world.repository.sessions[revoked_id] = replace(
        world.sessions[1], revoked_at=NOW - timedelta(days=1), revoke_reason="sign_out"
    )

    world.sign_out("all_devices")

    assert [event.payload["session_id"] for event in world.outbox.events] == [world.current.id]
    assert world.row(revoked_id).revoked_at == NOW - timedelta(days=1)


def test_sign_out_on_all_devices_leaves_expired_and_staff_sessions_alone() -> None:
    world = World(sessions_of_user=3)
    expired, staff = world.sessions[1], world.sessions[2]
    world.repository.sessions[expired.id] = replace(expired, expires_at=NOW)
    world.repository.sessions[staff.id] = replace(staff, kind="staff")

    world.sign_out("all_devices")

    assert world.row(expired.id).revoked_at is None
    assert world.row(staff.id).revoked_at is None
    assert [event.payload["session_id"] for event in world.outbox.events] == [world.current.id]
    assert world.access_state.marked_revoked == [world.current.id]


class FailingCommit(UnitOfWorkSpy):
    async def commit(self) -> None:
        await super().commit()
        raise RuntimeError("commit failed")


@pytest.mark.parametrize("operation", ["sign_out", "revoke"])
def test_tombstone_is_written_before_a_failing_commit_and_the_error_propagates(
    operation: str,
) -> None:
    world = World()
    world.unit_of_work = FailingCommit()

    with pytest.raises(RuntimeError, match="commit failed"):
        if operation == "sign_out":
            world.sign_out("this_device")
        else:
            world.revoke(world.sessions[1].id)

    target = world.current.id if operation == "sign_out" else world.sessions[1].id
    assert world.access_state.marked_revoked == [target]
    assert world.unit_of_work.commits == 1
    assert world.unit_of_work.rollbacks == 1
