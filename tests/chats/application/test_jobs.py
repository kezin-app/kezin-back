"""`chats.close_chats` as the worker runs it (story 19-7): the tick is the cutoff, and the live
frames wait for the commit. No job-run counts are asserted."""

import asyncio
from datetime import timedelta
from typing import Any, cast

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.after_commit import run_after_commit
from app.modules.chats.application.jobs import (
    CLOSE_CHATS_CRON,
    CLOSE_CHATS_JOB_NAME,
    close_chats_job,
)
from app.modules.chats.domain.enums import ChatState
from tests.chats.fakes import (
    NOW,
    FakeMembership,
    FakeOutbox,
    FakeRealtimeStore,
    InMemoryChatRepository,
    make_chat,
)


class _Session:
    """What the job reads of its session: the after-commit list in `info`."""

    def __init__(self) -> None:
        self.info: dict[str, Any] = {}


def _job(chats: InMemoryChatRepository, realtime: FakeRealtimeStore, outbox: FakeOutbox) -> Any:
    return close_chats_job(
        chats_for=lambda _session: chats,
        memberships_for=lambda _session: FakeMembership(),
        outbox_for=lambda _session: outbox,
        realtime_for=lambda: realtime,
        clock=lambda: NOW + timedelta(days=30),
    )


def test_the_job_is_named_and_runs_every_minute() -> None:
    job = _job(InMemoryChatRepository(), FakeRealtimeStore(), FakeOutbox())

    assert (job.name, job.cron) == (CLOSE_CHATS_JOB_NAME, CLOSE_CHATS_CRON)
    assert (CLOSE_CHATS_JOB_NAME, CLOSE_CHATS_CRON) == ("chats.close_chats", "* * * * *")


def test_a_periodic_run_closes_up_to_its_tick_and_publishes_only_after_the_commit() -> None:
    chats, outbox = InMemoryChatRepository(), FakeOutbox()
    due = chats.add(make_chat(read_only_at=NOW - timedelta(seconds=1)))
    after_tick = chats.add(make_chat(read_only_at=NOW + timedelta(seconds=1)))
    realtime = FakeRealtimeStore(connected={due.organizer_id})
    session = _Session()

    asyncio.run(
        _job(chats, realtime, outbox).handler(
            cast(AsyncSession, session), {"timestamp": int(NOW.timestamp())}
        )
    )

    assert chats.chats[due.event_id].state == ChatState.READ_ONLY
    assert chats.chats[due.event_id].read_only_since == NOW
    assert chats.chats[after_tick.event_id].state == ChatState.OPEN
    assert realtime.published == []  # not before the commit

    asyncio.run(run_after_commit(cast(AsyncSession, session)))

    assert [frame.frame["type"] for frame in realtime.published] == [
        "chat_state_changed",
        "unread_changed",
    ]


def test_a_run_without_a_due_chat_registers_nothing() -> None:
    chats = InMemoryChatRepository()
    chats.add(make_chat(read_only_at=NOW + timedelta(days=1)))
    session = _Session()

    asyncio.run(
        _job(chats, FakeRealtimeStore(), FakeOutbox()).handler(
            cast(AsyncSession, session), {"timestamp": int(NOW.timestamp())}
        )
    )

    assert session.info == {}
