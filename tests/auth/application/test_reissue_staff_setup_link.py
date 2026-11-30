import asyncio
import hashlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.common.contracts.staff_credentials import StaffCredentialsNotFound
from app.modules.auth.application.use_cases.reissue_staff_setup_link import (
    ReissueStaffSetupLinkUseCase,
)
from app.modules.auth.infrastructure.integrations.opaque_setup_token_generator import (
    OpaqueSetupTokenGenerator,
)
from tests.access_state import AccessStateStoreSpy
from tests.auth.fakes import InMemoryAuthRepository, OutboxSpy, auth_session, staff_credentials

NOW = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)


def _run(
    repository: InMemoryAuthRepository, outbox: OutboxSpy, access: AccessStateStoreSpy, user_id
):  # type: ignore[no-untyped-def]
    use_case = ReissueStaffSetupLinkUseCase(
        repository, outbox, access, OpaqueSetupTokenGenerator(), clock=lambda: NOW
    )
    return asyncio.run(use_case.execute(user_id))


def test_a_new_link_voids_the_password_the_lock_and_the_old_link() -> None:
    user_id = uuid4()
    repository = InMemoryAuthRepository()
    repository.staff_credentials[user_id] = staff_credentials(
        user_id,
        setup_token_hash="a" * 64,
        setup_token_expires_at=NOW + timedelta(hours=1),
        failed_attempts=3,
        locked_until=NOW + timedelta(minutes=10),
    )

    invite = _run(repository, OutboxSpy(), AccessStateStoreSpy(), user_id)

    stored = repository.staff_credentials[user_id]
    assert stored.password_hash is None and stored.password_set_at is None
    assert stored.failed_attempts == 0 and stored.locked_until is None
    assert stored.setup_token_hash == hashlib.sha256(invite.setup_token.encode()).hexdigest()
    assert stored.setup_token_hash != "a" * 64
    assert invite.expires_at == NOW + timedelta(hours=72)


def test_sessions_are_revoked_in_order_with_an_event_and_a_tombstone_each() -> None:
    user_id = uuid4()
    repository = InMemoryAuthRepository(
        auth_session(user_id, kind="staff"),
        auth_session(user_id, kind="staff"),
        auth_session(user_id, kind="staff", revoked_at=NOW - timedelta(hours=1)),
        auth_session(uuid4(), kind="staff"),
    )
    repository.staff_credentials[user_id] = staff_credentials(user_id)
    outbox, access = OutboxSpy(), AccessStateStoreSpy()

    _run(repository, outbox, access, user_id)

    revoked = [
        s for s in repository.sessions.values() if s.user_id == user_id and s.revoked_at == NOW
    ]
    assert len(revoked) == 2
    assert {s.revoke_reason for s in revoked} == {"account_status"}
    ids = [event.aggregate_id for event in outbox.events]
    assert ids == sorted(ids)
    assert {event.name for event in outbox.events} == {"auth.session.revoked"}
    assert sorted(access.marked_revoked) == ids
    assert repository.locked_staff == [user_id]


def test_a_disabled_account_stays_disabled() -> None:
    user_id = uuid4()
    disabled_at = NOW - timedelta(days=2)
    repository = InMemoryAuthRepository()
    repository.staff_credentials[user_id] = staff_credentials(user_id, disabled_at=disabled_at)

    _run(repository, OutboxSpy(), AccessStateStoreSpy(), user_id)

    assert repository.staff_credentials[user_id].disabled_at == disabled_at


def test_an_unknown_account_raises_and_writes_nothing() -> None:
    repository = InMemoryAuthRepository()
    outbox = OutboxSpy()

    with pytest.raises(StaffCredentialsNotFound):
        _run(repository, outbox, AccessStateStoreSpy(), uuid4())

    assert outbox.events == [] and repository.staff_credentials == {}
