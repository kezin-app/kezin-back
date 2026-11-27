"""`users.expire_identity_flags` with the real worker (users story 3-3; users.md §7 as amended).

Flags past `flagged_until` go with their dates of birth once no review references them; reviews
decided more than 30 days ago go first.
"""

import asyncio
import logging
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.core.jobs import defer_job_now
from app.modules.users.application.jobs import (
    EXPIRE_IDENTITY_FLAGS_CRON,
    EXPIRE_IDENTITY_FLAGS_JOB_NAME,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import (
    UserAgeReviewModel,
    UserIdentityFlagModel,
)
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration

JOBS_LOGGER = "app.core.jobs"


def _harness(settings: Any) -> OutboxHarness:
    return OutboxHarness(
        settings,
        events=build_event_registry(),
        subscribers=build_subscribers(),
        jobs=build_module_jobs(),
    )


class Seeder:
    def __init__(self, session_maker: async_sessionmaker[AsyncSession]) -> None:
        self.session_maker = session_maker

    async def flag(self, *, flagged_until: datetime) -> UUID:
        flag_id = uuid4()
        async with self.session_maker() as session:
            session.add(
                UserIdentityFlagModel(
                    id=flag_id,
                    identity_hash=uuid4().hex + uuid4().hex,
                    reason="under_age_registration",
                    flagged_until=flagged_until,
                    first_date_of_birth=date(2011, 4, 2),
                    created_at=flagged_until - timedelta(days=30),
                )
            )
            await session.commit()
        return flag_id

    async def review(self, flag_id: UUID, *, decided_at: datetime | None) -> UUID:
        review_id = uuid4()
        async with self.session_maker() as session:
            flag = await session.get(UserIdentityFlagModel, flag_id)
            assert flag is not None
            session.add(
                UserAgeReviewModel(
                    id=review_id,
                    flag_id=flag_id,
                    identity_hash=flag.identity_hash,
                    attempted_date_of_birth=date(2001, 4, 2),
                    status="open" if decided_at is None else "refused",
                    created_at=flag.created_at,
                    decided_at=decided_at,
                )
            )
            await session.commit()
        return review_id

    async def ids(self, model: Any) -> set[UUID]:
        async with self.session_maker() as session:
            return set((await session.execute(select(model.id))).scalars().all())


def test_the_job_deletes_expired_flags_and_old_decided_reviews(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    seed = Seeder(integration_session_maker)

    async def scenario() -> None:
        now = datetime.now(UTC)
        expired_31_days = await seed.flag(flagged_until=now - timedelta(days=1))
        active = await seed.flag(flagged_until=now + timedelta(days=5))
        expired_with_open_review = await seed.flag(flagged_until=now - timedelta(days=2))
        open_review = await seed.review(expired_with_open_review, decided_at=None)
        expired_with_recent_decision = await seed.flag(flagged_until=now - timedelta(days=3))
        recent_decision = await seed.review(
            expired_with_recent_decision, decided_at=now - timedelta(days=29)
        )
        expired_with_old_decision = await seed.flag(flagged_until=now - timedelta(days=40))
        old_decision = await seed.review(
            expired_with_old_decision, decided_at=now - timedelta(days=31)
        )

        async with _harness(integration_settings) as harness:
            with caplog.at_level(logging.INFO):
                for _ in range(2):
                    await defer_job_now(
                        harness.runtime.job_app, harness.jobs, EXPIRE_IDENTITY_FLAGS_JOB_NAME
                    )
                    await harness.run_until_idle()

        assert await seed.ids(UserIdentityFlagModel) == {
            active,
            expired_with_open_review,
            expired_with_recent_decision,
        }
        assert expired_31_days not in await seed.ids(UserIdentityFlagModel)
        assert await seed.ids(UserAgeReviewModel) == {open_review, recent_decision}
        assert old_decision not in await seed.ids(UserAgeReviewModel)
        succeeded = [
            record.getMessage()
            for record in caplog.records
            if record.name == JOBS_LOGGER
            and record.getMessage().startswith(
                f"job_succeeded job={EXPIRE_IDENTITY_FLAGS_JOB_NAME} "
            )
        ]
        assert len(succeeded) == 2
        assert "users_identity_flags_expired flags_deleted=2 age_reviews_deleted=1" in caplog.text

    asyncio.run(scenario())


def test_a_periodic_tick_expires_against_its_scheduled_time(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    seed = Seeder(integration_session_maker)

    async def scenario() -> None:
        tick = datetime(2026, 11, 26, 22, 30, tzinfo=UTC)
        before_tick = await seed.flag(flagged_until=tick - timedelta(seconds=1))
        after_tick = await seed.flag(flagged_until=tick + timedelta(hours=1))

        async with _harness(integration_settings) as harness:
            await harness.runtime.job_app.tasks[EXPIRE_IDENTITY_FLAGS_JOB_NAME].defer_async(
                timestamp=int(tick.timestamp())
            )
            await harness.run_until_idle()

        remaining = await seed.ids(UserIdentityFlagModel)
        assert after_tick in remaining
        assert before_tick not in remaining

    asyncio.run(scenario())


def test_the_worker_schedules_the_job_daily_at_half_past_three_in_almaty(
    integration_settings: Any,
) -> None:
    from app.worker import build_runtime

    runtime = build_runtime(integration_settings)
    periodic = {
        periodic_task.task.name: periodic_task.cron
        for periodic_task in runtime.job_app.periodic_registry.periodic_tasks.values()
    }
    assert periodic[EXPIRE_IDENTITY_FLAGS_JOB_NAME] == EXPIRE_IDENTITY_FLAGS_CRON == "30 22 * * *"
