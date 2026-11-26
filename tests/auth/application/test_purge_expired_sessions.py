import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.modules.auth.application.use_cases.purge_expired_sessions import (
    PurgeExpiredSessionsUseCase,
)
from tests.auth.fakes import InMemoryAuthRepository, UnitOfWorkSpy, auth_session

NOW = datetime(2026, 11, 25, 22, 0, tzinfo=UTC)


def test_only_sessions_ended_more_than_thirty_days_ago_are_deleted() -> None:
    user_id = uuid4()
    revoked_31 = auth_session(user_id, revoked_at=NOW - timedelta(days=31))
    revoked_29 = auth_session(user_id, revoked_at=NOW - timedelta(days=29))
    expired_31 = auth_session(user_id, expires_at=NOW - timedelta(days=31))
    expired_29 = auth_session(user_id, expires_at=NOW - timedelta(days=29))
    edge = auth_session(user_id, revoked_at=NOW - timedelta(days=30))
    active = auth_session(user_id, expires_at=NOW + timedelta(days=10))
    repository = InMemoryAuthRepository(
        revoked_31, revoked_29, expired_31, expired_29, edge, active
    )

    deleted = asyncio.run(
        PurgeExpiredSessionsUseCase(repository, UnitOfWorkSpy(), clock=lambda: NOW).execute()
    )

    assert deleted == 2
    assert set(repository.sessions) == {revoked_29.id, expired_29.id, edge.id, active.id}


def test_purge_runs_batches_and_commits_each_until_a_short_one() -> None:
    user_id = uuid4()
    repository = InMemoryAuthRepository(
        *(auth_session(user_id, revoked_at=NOW - timedelta(days=40)) for _ in range(5))
    )
    unit_of_work = UnitOfWorkSpy()

    deleted = asyncio.run(
        PurgeExpiredSessionsUseCase(
            repository, unit_of_work, clock=lambda: NOW, batch_size=2
        ).execute()
    )

    assert deleted == 5
    assert repository.purge_batches == [2, 2, 1]
    assert unit_of_work.commits == 3
    assert repository.sessions == {}


def test_a_second_run_finds_nothing() -> None:
    repository = InMemoryAuthRepository(auth_session(uuid4(), expires_at=NOW - timedelta(days=31)))
    use_case = PurgeExpiredSessionsUseCase(repository, UnitOfWorkSpy(), clock=lambda: NOW)

    assert asyncio.run(use_case.execute()) == 1
    assert asyncio.run(use_case.execute()) == 0


def test_batch_size_must_be_positive() -> None:
    with pytest.raises(ValueError, match="batch_size"):
        PurgeExpiredSessionsUseCase(InMemoryAuthRepository(), UnitOfWorkSpy(), batch_size=0)
