import asyncio
from datetime import timedelta

import pytest

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.auth.application.use_cases.get_current_staff import GetCurrentStaffUseCase
from app.modules.auth.domain.exceptions import InvalidTokenError, SessionIdleExpiredError
from tests.auth.staff_session_world import STAFF_NOW, StaffSessionWorld


def current(world: StaffSessionWorld):  # type: ignore[no-untyped-def]
    use_case = GetCurrentStaffUseCase(
        world.repository,
        world.accounts,
        world.people,
        world.activity,
        clock=lambda: STAFF_NOW,
    )
    return asyncio.run(use_case.execute(world.user_id, world.session.id))


def test_the_identity_and_the_idle_expiry_follow_the_last_activity() -> None:
    world = StaffSessionWorld(role="support", idle_for=timedelta(minutes=4), is_emergency=True)

    result = current(world)

    assert result.idle_expires_at == STAFF_NOW + timedelta(minutes=26)
    assert (result.staff.email, result.staff.display_name, result.staff.role) == (
        "anna@example.com",
        "Anna Admin",
        "support",
    )
    assert result.staff.user_id == world.user_id and result.staff.is_emergency is True


@pytest.mark.parametrize("idle_for", [timedelta(minutes=31), None])
def test_an_idle_session_is_refused(idle_for: timedelta | None) -> None:
    world = StaffSessionWorld(idle_for=idle_for)

    with pytest.raises(SessionIdleExpiredError):
        current(world)


def test_a_redis_error_is_a_failure() -> None:
    world = StaffSessionWorld()
    world.activity.fail = True

    with pytest.raises(DependencyUnavailableError):
        current(world)


def test_credentials_that_are_gone_are_an_invalid_token() -> None:
    world = StaffSessionWorld()
    world.repository.staff_credentials.clear()

    with pytest.raises(InvalidTokenError):
        current(world)
