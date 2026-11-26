"""Purge of `auth_user_activity_days` with in-memory doubles (story 2-10)."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

from app.modules.auth.application.use_cases.purge_activity_days import PurgeActivityDaysUseCase
from tests.auth.fakes import InMemoryAuthRepository

# 09:30 UTC is 14:30 in Almaty.
NOW = datetime(2026, 11, 25, 9, 30, tzinfo=UTC)
TODAY = date(2026, 11, 25)


def _repository_with_days(*ages: int) -> InMemoryAuthRepository:
    repository = InMemoryAuthRepository()
    for age in ages:
        repository.activity_days[(TODAY - timedelta(days=age), uuid4())] = True
    return repository


def test_purge_deletes_rows_older_than_thirty_five_days_only() -> None:
    repository = _repository_with_days(0, 34, 35, 36, 60)
    use_case = PurgeActivityDaysUseCase(repository, clock=lambda: NOW)

    assert asyncio.run(use_case.execute()) == 2
    assert sorted((TODAY - day).days for day, _ in repository.activity_days) == [0, 34, 35]
    assert asyncio.run(use_case.execute()) == 0


def test_purge_measures_age_from_the_almaty_day() -> None:
    repository = _repository_with_days(35, 36)
    # 19:30 UTC on the 25th is already the 26th in Almaty, so the 35-day row is now 36 days old.
    evening = datetime(2026, 11, 25, 19, 30, tzinfo=UTC)

    asyncio.run(PurgeActivityDaysUseCase(repository, clock=lambda: evening).execute())

    assert repository.activity_days == {}
