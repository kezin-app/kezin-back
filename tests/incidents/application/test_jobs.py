"""The incidents jobs: names, schedules, and a periodic run that uses its scheduled tick as the
clock (story 23-7; incidents.md §7; SPEC DEC-I1)."""

import asyncio
from datetime import UTC, datetime
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.incidents.application.jobs import (
    ERASE_NOTICE_RECIPIENTS_CRON,
    ERASE_NOTICE_RECIPIENTS_JOB_NAME,
    FLAG_DEADLINES_CRON,
    FLAG_DEADLINES_JOB_NAME,
    erase_notice_recipients_job,
    flag_deadlines_job,
)
from tests.incidents.application.use_cases.test_erase_notice_recipients import FakeNotices
from tests.incidents.application.use_cases.test_flag_incident_deadlines import (
    FakeDeadlines,
    RecordingAlerts,
)

SESSION = cast(AsyncSession, object())
TICK = datetime(2026, 12, 5, 22, 45, tzinfo=UTC)
NEVER = datetime(2000, 1, 1, tzinfo=UTC)


def test_the_jobs_are_named_and_scheduled_as_the_contract_says() -> None:
    deadlines = flag_deadlines_job(
        deadlines_for=lambda session: FakeDeadlines([]), alerts=RecordingAlerts([])
    )
    erasure = erase_notice_recipients_job(notices_for=lambda session: FakeNotices(0))

    assert (deadlines.name, deadlines.cron) == (FLAG_DEADLINES_JOB_NAME, FLAG_DEADLINES_CRON)
    assert (FLAG_DEADLINES_JOB_NAME, FLAG_DEADLINES_CRON) == (
        "incidents.flag_deadlines",
        "*/15 * * * *",
    )
    assert (erasure.name, erasure.cron) == (
        ERASE_NOTICE_RECIPIENTS_JOB_NAME,
        ERASE_NOTICE_RECIPIENTS_CRON,
    )
    assert (ERASE_NOTICE_RECIPIENTS_JOB_NAME, ERASE_NOTICE_RECIPIENTS_CRON) == (
        "incidents.erase_notice_recipients",
        "45 22 * * *",
    )


def test_a_periodic_run_uses_its_tick_and_a_manual_run_the_clock() -> None:
    deadlines = FakeDeadlines([])
    job = flag_deadlines_job(
        deadlines_for=lambda session: deadlines, alerts=RecordingAlerts([]), clock=lambda: NEVER
    )

    asyncio.run(job.handler(SESSION, {"timestamp": int(TICK.timestamp())}))
    asyncio.run(job.handler(SESSION, {}))

    assert deadlines.listed_at == [TICK, NEVER]


def test_the_erasure_cutoff_follows_the_tick() -> None:
    notices = FakeNotices(0)
    job = erase_notice_recipients_job(notices_for=lambda session: notices, clock=lambda: NEVER)

    asyncio.run(job.handler(SESSION, {"timestamp": int(TICK.timestamp())}))

    assert notices.calls[0][0] == datetime(2025, 12, 5, 22, 45, tzinfo=UTC)
