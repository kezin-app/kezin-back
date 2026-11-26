"""The purge job of `auth_user_activity_days` with in-memory doubles (story 2-10)."""

import asyncio
import logging
from datetime import UTC, date, datetime, timedelta
from typing import cast
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.application.jobs import (
    PURGE_ACTIVITY_DAYS_CRON,
    PURGE_ACTIVITY_DAYS_JOB_NAME,
    purge_activity_days_job,
)
from tests.auth.fakes import InMemoryAuthRepository

# 09:30 UTC is 14:30 in Almaty.
NOW = datetime(2026, 11, 25, 9, 30, tzinfo=UTC)
TODAY = date(2026, 11, 25)
DB_SESSION = cast(AsyncSession, object())


def _repository_with_days(*ages: int) -> InMemoryAuthRepository:
    repository = InMemoryAuthRepository()
    for age in ages:
        repository.activity_days[(TODAY - timedelta(days=age), uuid4())] = True
    return repository


def test_purge_job_is_daily_and_logs_only_the_count(caplog: pytest.LogCaptureFixture) -> None:
    repository = _repository_with_days(1, 40)
    sessions_used: list[object] = []

    def repository_for(session: AsyncSession) -> InMemoryAuthRepository:
        sessions_used.append(session)
        return repository

    job = purge_activity_days_job(repository_for, clock=lambda: NOW)
    with caplog.at_level(logging.INFO, logger="app.modules.auth.application.jobs"):
        asyncio.run(job.handler(DB_SESSION, {}))

    assert job.name == PURGE_ACTIVITY_DAYS_JOB_NAME == "auth.purge_activity_days"
    assert job.cron == PURGE_ACTIVITY_DAYS_CRON == "30 22 * * *"
    assert sessions_used == [DB_SESSION]
    assert len(repository.activity_days) == 1
    assert [record.getMessage() for record in caplog.records] == [
        "auth_activity_days_purged deleted=1"
    ]


def test_a_periodic_run_purges_against_its_tick_not_the_clock() -> None:
    repository = _repository_with_days(35, 36)
    # The tick is 09:30 UTC on the 25th; the retry runs on the 26th in Almaty.
    retry_clock = datetime(2026, 11, 25, 19, 30, tzinfo=UTC)
    job = purge_activity_days_job(lambda session: repository, clock=lambda: retry_clock)

    asyncio.run(job.handler(DB_SESSION, {"timestamp": int(NOW.timestamp())}))

    assert [(TODAY - day).days for day, _ in repository.activity_days] == [35]
