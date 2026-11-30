import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.common.contracts.staff_credentials import StaffCredentialsNotFound
from app.modules.auth.application.use_cases.enable_staff_account import EnableStaffAccountUseCase
from tests.auth.fakes import InMemoryAuthRepository, staff_credentials

NOW = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)


def test_enabling_clears_only_the_disabled_time() -> None:
    user_id = uuid4()
    locked = NOW + timedelta(minutes=5)
    repository = InMemoryAuthRepository()
    repository.staff_credentials[user_id] = staff_credentials(
        user_id, disabled_at=NOW, locked_until=locked, failed_attempts=2, password_hash=None
    )

    asyncio.run(EnableStaffAccountUseCase(repository).execute(user_id))

    stored = repository.staff_credentials[user_id]
    assert stored.disabled_at is None
    assert (stored.locked_until, stored.failed_attempts, stored.password_hash) == (locked, 2, None)


def test_enabling_an_enabled_account_changes_nothing() -> None:
    user_id = uuid4()
    repository = InMemoryAuthRepository()
    original = staff_credentials(user_id)
    repository.staff_credentials[user_id] = original

    asyncio.run(EnableStaffAccountUseCase(repository).execute(user_id))

    assert repository.staff_credentials[user_id] == original


def test_an_unknown_member_raises() -> None:
    with pytest.raises(StaffCredentialsNotFound):
        asyncio.run(EnableStaffAccountUseCase(InMemoryAuthRepository()).execute(uuid4()))
