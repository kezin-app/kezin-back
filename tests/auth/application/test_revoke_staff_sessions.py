import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.common.contracts.staff_credentials import StaffCredentialsNotFound
from app.modules.auth.application.use_cases.revoke_staff_sessions import (
    RevokeStaffSessionsUseCase,
)
from tests.access_state import AccessStateStoreSpy
from tests.auth.fakes import InMemoryAuthRepository, OutboxSpy, auth_session, staff_credentials

NOW = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)


def _use_case(repository, outbox, access):  # type: ignore[no-untyped-def]
    return RevokeStaffSessionsUseCase(repository, outbox, access, clock=lambda: NOW)


def test_every_open_session_is_revoked_and_counted() -> None:
    user_id = uuid4()
    repository = InMemoryAuthRepository(
        auth_session(user_id, kind="staff"),
        auth_session(user_id, kind="staff"),
        auth_session(user_id, kind="staff", revoked_at=NOW),
    )
    repository.staff_credentials[user_id] = staff_credentials(user_id)
    outbox, access = OutboxSpy(), AccessStateStoreSpy()

    count = asyncio.run(_use_case(repository, outbox, access).execute(user_id))

    assert count == 2
    assert len(outbox.events) == 2
    assert len(access.marked_revoked) == 2


def test_a_member_without_sessions_revokes_none() -> None:
    user_id = uuid4()
    repository = InMemoryAuthRepository()
    repository.staff_credentials[user_id] = staff_credentials(user_id)

    assert (
        asyncio.run(_use_case(repository, OutboxSpy(), AccessStateStoreSpy()).execute(user_id)) == 0
    )


def test_an_unknown_member_raises_before_any_session_is_touched() -> None:
    user_id = uuid4()
    repository = InMemoryAuthRepository(auth_session(user_id, kind="staff"))
    outbox = OutboxSpy()

    with pytest.raises(StaffCredentialsNotFound):
        asyncio.run(_use_case(repository, outbox, AccessStateStoreSpy()).execute(user_id))

    assert outbox.events == []
    assert all(s.revoked_at is None for s in repository.sessions.values())
