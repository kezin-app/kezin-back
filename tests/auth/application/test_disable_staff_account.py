import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.common.contracts.staff_credentials import StaffCredentialsNotFound
from app.modules.auth.application.use_cases.disable_staff_account import DisableStaffAccountUseCase
from tests.access_state import AccessStateStoreSpy
from tests.auth.fakes import InMemoryAuthRepository, OutboxSpy, auth_session, staff_credentials

NOW = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)


def _use_case(repository, outbox, access):  # type: ignore[no-untyped-def]
    return DisableStaffAccountUseCase(repository, outbox, access, clock=lambda: NOW)


def test_disabling_sets_the_time_and_revokes_the_sessions() -> None:
    user_id = uuid4()
    repository = InMemoryAuthRepository(auth_session(user_id, kind="staff"))
    repository.staff_credentials[user_id] = staff_credentials(user_id)
    outbox, access = OutboxSpy(), AccessStateStoreSpy()

    asyncio.run(_use_case(repository, outbox, access).execute(user_id))

    assert repository.staff_credentials[user_id].disabled_at == NOW
    (session,) = repository.sessions.values()
    assert (session.revoked_at, session.revoke_reason) == (NOW, "account_status")
    assert [event.name for event in outbox.events] == ["auth.session.revoked"]


def test_disabling_twice_keeps_the_first_time() -> None:
    user_id = uuid4()
    first = NOW - timedelta(days=3)
    repository = InMemoryAuthRepository()
    repository.staff_credentials[user_id] = staff_credentials(user_id, disabled_at=first)

    asyncio.run(_use_case(repository, OutboxSpy(), AccessStateStoreSpy()).execute(user_id))

    assert repository.staff_credentials[user_id].disabled_at == first


def test_an_unknown_member_raises() -> None:
    with pytest.raises(StaffCredentialsNotFound):
        asyncio.run(
            _use_case(InMemoryAuthRepository(), OutboxSpy(), AccessStateStoreSpy()).execute(uuid4())
        )
