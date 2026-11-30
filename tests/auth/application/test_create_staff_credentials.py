import asyncio
import hashlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.common.contracts.staff_credentials import StaffEmailTaken
from app.modules.auth.application.use_cases.create_staff_credentials import (
    CreateStaffCredentialsUseCase,
)
from app.modules.auth.infrastructure.integrations.opaque_setup_token_generator import (
    OpaqueSetupTokenGenerator,
)
from tests.auth.fakes import InMemoryAuthRepository

NOW = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)


def _use_case(repository: InMemoryAuthRepository) -> CreateStaffCredentialsUseCase:
    return CreateStaffCredentialsUseCase(repository, OpaqueSetupTokenGenerator(), clock=lambda: NOW)


def test_credentials_are_stored_with_only_the_token_hash() -> None:
    repository = InMemoryAuthRepository()
    user_id = uuid4()

    invite = asyncio.run(_use_case(repository).execute(user_id, " Anna@Example.COM ", True))

    stored = repository.staff_credentials[user_id]
    assert stored.email == "anna@example.com"
    assert stored.is_emergency is True
    assert stored.password_hash is None
    assert stored.setup_token_hash == hashlib.sha256(invite.setup_token.encode()).hexdigest()
    assert invite.setup_token not in (stored.setup_token_hash or "")
    assert invite.expires_at == NOW + timedelta(hours=72) == stored.setup_token_expires_at
    assert len(invite.setup_token) >= 32


def test_each_invite_has_its_own_token() -> None:
    repository = InMemoryAuthRepository()
    first = asyncio.run(_use_case(repository).execute(uuid4(), "a@example.com", False))
    second = asyncio.run(_use_case(repository).execute(uuid4(), "b@example.com", False))

    assert first.setup_token != second.setup_token


def test_a_taken_email_is_refused_whatever_its_case() -> None:
    repository = InMemoryAuthRepository()
    asyncio.run(_use_case(repository).execute(uuid4(), "taken@example.com", False))

    with pytest.raises(StaffEmailTaken):
        asyncio.run(_use_case(repository).execute(uuid4(), "TAKEN@example.com", False))

    assert len(repository.staff_credentials) == 1


def test_an_account_with_credentials_already_is_refused() -> None:
    repository = InMemoryAuthRepository()
    user_id = uuid4()
    asyncio.run(_use_case(repository).execute(user_id, "one@example.com", False))

    with pytest.raises(StaffEmailTaken):
        asyncio.run(_use_case(repository).execute(user_id, "two@example.com", False))
