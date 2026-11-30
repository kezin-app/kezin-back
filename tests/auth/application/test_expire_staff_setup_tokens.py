import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.modules.auth.application.use_cases.expire_staff_setup_tokens import (
    ExpireStaffSetupTokensUseCase,
)
from tests.auth.fakes import InMemoryAuthRepository, staff_credentials

NOW = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)


def test_only_expired_links_are_cleared_and_the_run_is_repeatable() -> None:
    expired, boundary, live, no_link = uuid4(), uuid4(), uuid4(), uuid4()
    repository = InMemoryAuthRepository()
    repository.staff_credentials = {
        expired: staff_credentials(
            expired, setup_token_hash="a" * 64, setup_token_expires_at=NOW - timedelta(seconds=1)
        ),
        boundary: staff_credentials(
            boundary, setup_token_hash="b" * 64, setup_token_expires_at=NOW
        ),
        live: staff_credentials(
            live, setup_token_hash="c" * 64, setup_token_expires_at=NOW + timedelta(hours=1)
        ),
        no_link: staff_credentials(no_link),
    }
    use_case = ExpireStaffSetupTokensUseCase(repository, clock=lambda: NOW)

    assert asyncio.run(use_case.execute()) == 2
    assert asyncio.run(use_case.execute()) == 0

    stored = repository.staff_credentials
    assert (stored[expired].setup_token_hash, stored[expired].setup_token_expires_at) == (
        None,
        None,
    )
    assert stored[boundary].setup_token_hash is None
    assert stored[live].setup_token_hash == "c" * 64
