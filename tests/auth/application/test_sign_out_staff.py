import asyncio

import pytest

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.auth.application.use_cases.sign_out_staff import SignOutStaffUseCase
from tests.auth.fakes import auth_session
from tests.auth.staff_session_world import STAFF_NOW, StaffSessionWorld


def sign_out(world: StaffSessionWorld):  # type: ignore[no-untyped-def]
    use_case = SignOutStaffUseCase(
        world.repository,
        world.outbox,
        world.access_state,
        world.unit_of_work,
        clock=lambda: STAFF_NOW,
    )
    return asyncio.run(use_case.execute(world.user_id, world.session.id))


def test_sign_out_revokes_the_session_with_a_tombstone_before_the_commit() -> None:
    world = StaffSessionWorld()
    other = auth_session(world.user_id, kind="staff")
    world.repository.sessions[other.id] = other

    sign_out(world)

    assert world.row.revoked_at == STAFF_NOW
    assert world.row.revoke_reason == "sign_out"
    assert world.row.revoked_by_session_id is None
    assert world.repository.sessions[other.id].revoked_at is None
    assert world.event_names() == ["auth.session.revoked"]
    assert world.outbox.events[0].payload["reason"] == "sign_out"
    assert world.access_state.marked_revoked == [world.session.id]
    assert world.unit_of_work.commits == 1 and world.unit_of_work.rollbacks == 0


def test_signing_out_a_session_that_is_revoked_already_is_a_success() -> None:
    world = StaffSessionWorld()
    sign_out(world)

    sign_out(world)

    assert world.event_names() == ["auth.session.revoked"]
    assert world.unit_of_work.rollbacks == 0


def test_a_tombstone_failure_rolls_the_revocation_back() -> None:
    world = StaffSessionWorld()

    async def failing(session_ids):  # type: ignore[no-untyped-def]
        raise DependencyUnavailableError("redis")

    world.access_state.mark_sessions_revoked = failing  # type: ignore[method-assign]

    with pytest.raises(DependencyUnavailableError):
        sign_out(world)

    assert world.unit_of_work.commits == 0 and world.unit_of_work.rollbacks == 1
