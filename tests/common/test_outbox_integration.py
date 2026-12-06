import asyncio
import logging
import os
import time
from collections.abc import Callable, Generator
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg import AsyncConnection
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.events.envelope import DomainEvent, EventEnvelope
from app.common.events.jobs import JobDefinition
from app.common.events.json_safe import InvalidPayloadError
from app.common.events.outbox import InvalidJobRequestError, UnregisteredEventError
from app.common.idempotency.purge import (
    PURGE_IDEMPOTENCY_KEYS_CRON,
    PURGE_IDEMPOTENCY_KEYS_JOB,
    PURGE_IDEMPOTENCY_KEYS_JOB_NAME,
)
from app.core.database import create_engine
from app.core.jobs import (
    ProcrastinateJobDeferrer,
    UnknownJobError,
    defer_job_now,
    delivery_lock,
    delivery_queueing_lock,
    retry_stalled_jobs,
)
from app.core.outbox import delivery as delivery_module
from app.core.outbox import dispatcher as dispatcher_module
from app.core.outbox.delivery import ATTEMPT_LIMIT_REASON, DeliveryOutcome, EventDelivery
from app.core.outbox.dispatcher import DISPATCHER_SUBSCRIBER, JobDeferrer, OutboxDispatcher
from app.core.outbox.store import JOB_REQUEST_AGGREGATE_TYPE, OutboxStore
from app.modules.audits.application.jobs import (
    PURGE_ACCESS_LOG_CRON,
    PURGE_ACCESS_LOG_JOB_NAME,
    VERIFY_CHAIN_CRON,
    VERIFY_CHAIN_JOB_NAME,
)
from app.modules.auth.application.jobs import (
    EXPIRE_STAFF_SETUP_TOKENS_CRON,
    EXPIRE_STAFF_SETUP_TOKENS_JOB_NAME,
    PURGE_ACTIVITY_DAYS_CRON,
    PURGE_ACTIVITY_DAYS_JOB_NAME,
    PURGE_EXPIRED_SESSIONS_CRON,
    PURGE_EXPIRED_SESSIONS_JOB_NAME,
)
from app.modules.events.application.jobs import (
    AUTO_APPROVE_OVERDUE_REVIEWS_CRON,
    AUTO_APPROVE_OVERDUE_REVIEWS_JOB_NAME,
    COMPLETE_FINISHED_CRON,
    COMPLETE_FINISHED_JOB_NAME,
    EMIT_STARTED_CRON,
    EMIT_STARTED_JOB_NAME,
)
from app.modules.legal_documents.application.jobs import (
    ACTIVATE_DUE_VERSIONS_CRON,
    ACTIVATE_DUE_VERSIONS_JOB_NAME,
)
from app.modules.media.application.jobs import (
    PURGE_ABANDONED_UPLOADS_CRON,
    PURGE_ABANDONED_UPLOADS_JOB_NAME,
    PURGE_ORPHANS_CRON,
    PURGE_ORPHANS_JOB_NAME,
    PURGE_REMOVED_CRON,
    PURGE_REMOVED_JOB_NAME,
)
from app.modules.reports.application.jobs import (
    CLOSE_ANSWERED_CASES_CRON,
    CLOSE_ANSWERED_CASES_JOB_NAME,
    DISPATCH_MODERATION_ACTIONS_CRON,
    DISPATCH_MODERATION_ACTIONS_JOB_NAME,
    EXPIRE_AUTOMATED_DECISIONS_CRON,
    EXPIRE_AUTOMATED_DECISIONS_JOB_NAME,
    FINALIZE_PHOTO_DECISIONS_CRON,
    FINALIZE_PHOTO_DECISIONS_JOB_NAME,
    FLAG_CASE_DEADLINES_CRON,
    FLAG_CASE_DEADLINES_JOB_NAME,
    PURGE_RETAINED_CASES_CRON,
    PURGE_RETAINED_CASES_JOB_NAME,
)
from app.modules.requests.application.jobs import (
    PURGE_COMPLETED_CRON,
    PURGE_COMPLETED_JOB_NAME,
)
from app.modules.users.application.jobs import (
    EXPIRE_DATA_EXPORTS_CRON,
    EXPIRE_DATA_EXPORTS_JOB_NAME,
    EXPIRE_IDENTITY_FLAGS_CRON,
    EXPIRE_IDENTITY_FLAGS_JOB_NAME,
    PROCESS_ACCOUNT_DELETIONS_CRON,
    PROCESS_ACCOUNT_DELETIONS_JOB_NAME,
    RELEASE_HELD_SCOPES_CRON,
)
from app.modules.users.domain.rules.legal_holds import RELEASE_HELD_SCOPES_JOB_NAME
from app.worker import heartbeat_is_fresh
from tests.outbox_harness import (
    CREATE_EFFECTS_TABLE,
    DROP_EFFECTS_TABLE,
    NOTE_CHANGED,
    NOTE_CREATED,
    RECORD_JOB,
    OutboxHarness,
    RecordingSubscriber,
    record_job_effect,
)

pytestmark = pytest.mark.integration

DELIVERY_LOGGER = "app.core.outbox.delivery"
DISPATCHER_LOGGER = "app.core.outbox.dispatcher"
JOBS_LOGGER = "app.core.jobs"
WORKER_LOGGER = "app.worker"
MAX_ATTEMPTS = 10


async def _run_ddl(settings: Any, statement: str) -> None:
    engine = create_engine(
        settings.database_url_async,
        connect_timeout=settings.database_connect_timeout,
    )
    try:
        async with engine.begin() as connection:
            await connection.execute(text(statement))
    finally:
        await engine.dispose()


@pytest.fixture()
def outbox_settings(
    integration_settings: Any,
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> Generator[Any]:
    asyncio.run(_run_ddl(integration_settings, DROP_EFFECTS_TABLE))
    asyncio.run(_run_ddl(integration_settings, CREATE_EFFECTS_TABLE))
    try:
        yield integration_settings
    finally:
        asyncio.run(_run_ddl(integration_settings, DROP_EFFECTS_TABLE))


def _fails_first(times: int) -> Callable[[EventEnvelope, int], bool]:
    return lambda _event, attempt: attempt <= times


def _always_fails(_event: EventEnvelope, _attempt: int) -> bool:
    return True


def test_committed_event_is_delivered_once_to_every_subscriber(outbox_settings: Any) -> None:
    first = RecordingSubscriber("tests.first")
    second = RecordingSubscriber("tests.second")
    other_event = RecordingSubscriber("tests.other_event", event_name=NOTE_CHANGED)

    async def scenario() -> None:
        async with OutboxHarness(
            outbox_settings, subscribers=[first, second, other_event]
        ) as harness:
            event = await harness.emit(uuid4(), payload={"title": "synthetic"})
            assert (event.aggregate_type, event.aggregate_seq) == ("note", 1)

            await harness.run_until_idle()

            effects = await harness.effects()
            assert sorted((effect.subscriber, effect.outbox_id) for effect in effects) == [
                ("tests.first", event.outbox_id),
                ("tests.second", event.outbox_id),
            ]
            assert sorted(
                tuple(row)
                for row in await harness.rows("SELECT subscriber, outbox_id FROM event_inbox")
            ) == [("tests.first", event.outbox_id), ("tests.second", event.outbox_id)]
            assert (
                await harness.scalar(
                    "SELECT dispatched_at IS NOT NULL FROM outbox_events WHERE outbox_id = :id",
                    id=event.outbox_id,
                )
                is True
            )
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())
    assert other_event.attempts == {}


def test_rolled_back_event_leaves_no_row_and_is_not_delivered(outbox_settings: Any) -> None:
    subscriber = RecordingSubscriber("tests.first")

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, subscribers=[subscriber]) as harness:
            await harness.emit(uuid4(), commit=False)

            assert await harness.count("outbox_events") == 0
            assert await harness.runtime.dispatcher.dispatch_batch() == 0
            await harness.run_for(0.5)

            assert await harness.count("procrastinate_jobs") == 0
            assert await harness.effects() == []

    asyncio.run(scenario())
    assert subscriber.attempts == {}


def test_emitter_assigns_one_sequence_per_aggregate_under_concurrency(
    outbox_settings: Any,
) -> None:
    async def scenario() -> None:
        async with OutboxHarness(outbox_settings) as harness:
            aggregate_id = uuid4()
            other_aggregate_id = uuid4()

            await asyncio.gather(*(harness.emit(aggregate_id) for _ in range(8)))
            other = await harness.emit(other_aggregate_id)

            sequences = await harness.rows(
                "SELECT aggregate_seq FROM outbox_events WHERE aggregate_id = :id "
                "ORDER BY aggregate_seq",
                id=aggregate_id,
            )
            assert [row.aggregate_seq for row in sequences] == list(range(1, 9))
            assert other.aggregate_seq == 1

    asyncio.run(scenario())


def test_store_refuses_unregistered_events_and_malformed_job_requests(
    outbox_settings: Any,
) -> None:
    async def scenario() -> None:
        async with OutboxHarness(outbox_settings) as harness:
            async with harness.session_maker() as session:
                store = OutboxStore(session, harness.events)
                with pytest.raises(UnregisteredEventError, match="tests.note.deleted v1"):
                    await store.emit(DomainEvent(name="tests.note.deleted", aggregate_id=uuid4()))
                with pytest.raises(UnregisteredEventError, match="tests.note.created v2"):
                    await store.emit(
                        DomainEvent(name=NOTE_CREATED, aggregate_id=uuid4(), version=2)
                    )
            with pytest.raises(InvalidJobRequestError, match="<module>.<job>"):
                await harness.request_job("record")
            with pytest.raises(InvalidJobRequestError, match="time zone"):
                await harness.request_job(RECORD_JOB.name, schedule_at=datetime(2030, 1, 1))

            assert await harness.count("outbox_events") == 0

    asyncio.run(scenario())


def test_redelivered_job_runs_the_effect_once(outbox_settings: Any) -> None:
    subscriber = RecordingSubscriber("tests.first")

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, subscribers=[subscriber]) as harness:
            event = await harness.emit(uuid4())
            await harness.run_until_idle()
            assert len(await harness.effects()) == 1

            # The same delivery is queued again, as after a dispatcher crash or a manual retry.
            async with harness.pool.connection() as connection:
                await ProcrastinateJobDeferrer(harness.runtime.job_app).defer_delivery(
                    connection,
                    subscriber=subscriber.name,
                    outbox_id=event.outbox_id,
                    event_name=event.name,
                    aggregate_id=event.aggregate_id,
                )
            assert await harness.count("procrastinate_jobs") == 1
            await harness.run_until_idle()

            assert len(await harness.effects()) == 1
            assert await harness.count("event_inbox") == 1
            delivery = EventDelivery(harness.session_maker, harness.subscribers)
            assert (
                await delivery.deliver(
                    subscriber=subscriber.name,
                    outbox_id=event.outbox_id,
                    event_name=event.name,
                    previous_attempts=0,
                )
                is DeliveryOutcome.DUPLICATE
            )

    asyncio.run(scenario())
    assert sum(subscriber.attempts.values()) == 1


def test_events_of_one_aggregate_arrive_in_order_when_the_first_is_retried(
    outbox_settings: Any,
) -> None:
    subscriber = RecordingSubscriber(
        "tests.first",
        fails=lambda event, attempt: event.aggregate_seq == 1 and attempt <= 2,
    )

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, subscribers=[subscriber]) as harness:
            aggregate_id = uuid4()
            for _ in range(3):
                await harness.emit(aggregate_id)

            await harness.run_until_idle()

            assert [effect.aggregate_seq for effect in await harness.effects()] == [1, 2, 3]
            locks = await harness.rows(
                "SELECT DISTINCT lock, lock_mode::text FROM procrastinate_jobs"
            )
            assert [tuple(row) for row in locks] in (
                [],
                [(delivery_lock(subscriber.name, aggregate_id), "ordered")],
            )

    asyncio.run(scenario())
    assert subscriber.seen == [1, 1, 1, 2, 3]


def test_failing_aggregate_does_not_hold_back_another_aggregate(outbox_settings: Any) -> None:
    failing_aggregate_id = uuid4()
    subscriber = RecordingSubscriber(
        "tests.first",
        fails=lambda event, _attempt: event.aggregate_id == failing_aggregate_id,
    )

    async def scenario() -> None:
        async with OutboxHarness(
            outbox_settings,
            subscribers=[subscriber],
            retry_base_seconds=0.2,
            retry_max_seconds=0.2,
        ) as harness:
            failing = await harness.emit(failing_aggregate_id)
            await harness.emit(failing_aggregate_id)
            healthy_aggregate_id = uuid4()
            await harness.emit(healthy_aggregate_id)
            await harness.emit(healthy_aggregate_id)

            async def healthy_delivered_while_failing_retries() -> bool:
                return (
                    len(await harness.effects()) == 2
                    and subscriber.attempts.get(failing.outbox_id, 0) >= 2
                )

            await harness.run_until(healthy_delivered_while_failing_retries)

            effects = await harness.effects()
            assert [(effect.aggregate_id, effect.aggregate_seq) for effect in effects] == [
                (healthy_aggregate_id, 1),
                (healthy_aggregate_id, 2),
            ]
            assert await harness.count("outbox_dead_letters") == 0
            waiting = await harness.rows(
                "SELECT lock FROM procrastinate_jobs WHERE status = 'todo' ORDER BY id"
            )
            assert [row.lock for row in waiting] == [
                delivery_lock(subscriber.name, failing_aggregate_id)
            ] * 2

    asyncio.run(scenario())


def test_retry_of_one_subscriber_does_not_rerun_the_other(outbox_settings: Any) -> None:
    flaky = RecordingSubscriber("tests.flaky", fails=_fails_first(3))
    steady = RecordingSubscriber("tests.steady")

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, subscribers=[flaky, steady]) as harness:
            event = await harness.emit(uuid4())

            await harness.run_until_idle()

            assert sorted(effect.subscriber for effect in await harness.effects()) == [
                "tests.flaky",
                "tests.steady",
            ]
            assert flaky.attempts == {event.outbox_id: 4}
            assert steady.attempts == {event.outbox_id: 1}

    asyncio.run(scenario())


def test_tenth_failure_writes_one_dead_letter_and_frees_the_aggregate(
    outbox_settings: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    subscriber = RecordingSubscriber(
        "tests.first",
        fails=lambda event, _attempt: event.aggregate_seq == 1,
    )
    emitted: list[EventEnvelope] = []

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, subscribers=[subscriber]) as harness:
            aggregate_id = uuid4()
            emitted.append(await harness.emit(aggregate_id))
            emitted.append(await harness.emit(aggregate_id))

            with caplog.at_level(logging.ERROR, logger=DELIVERY_LOGGER):
                await harness.run_until_idle(timeout=60.0)
                # Nothing is left to retry: more worker time must not add an attempt.
                await harness.run_for(0.5)

            dead_letters = await harness.rows(
                "SELECT subscriber, outbox_id, name, attempts, last_error FROM outbox_dead_letters"
            )
            assert [tuple(row) for row in dead_letters] == [
                (
                    subscriber.name,
                    emitted[0].outbox_id,
                    NOTE_CREATED,
                    MAX_ATTEMPTS,
                    "tests.outbox_harness.SyntheticSubscriberError",
                )
            ]
            # The failed event has no effect and no inbox row; the later one is delivered.
            assert [effect.aggregate_seq for effect in await harness.effects()] == [2]
            assert [
                tuple(row) for row in await harness.rows("SELECT outbox_id FROM event_inbox")
            ] == [(emitted[1].outbox_id,)]

    asyncio.run(scenario())

    assert subscriber.attempts == {emitted[0].outbox_id: MAX_ATTEMPTS, emitted[1].outbox_id: 1}
    assert subscriber.seen == [1] * MAX_ATTEMPTS + [2]
    errors = [record for record in caplog.records if record.name == DELIVERY_LOGGER]
    assert len(errors) == 1
    assert errors[0].levelno == logging.ERROR
    message = errors[0].getMessage()
    assert f"outbox_id={emitted[0].outbox_id}" in message
    assert f"subscriber={subscriber.name}" in message


class _PoisonDeferrer:
    """Refuses the deliveries of chosen events with an error that is not a taken lock."""

    def __init__(self, inner: JobDeferrer, poisoned: set[UUID]) -> None:
        self._inner = inner
        self._poisoned = poisoned

    async def defer_delivery(self, connection: AsyncConnection[Any], **arguments: Any) -> None:
        await self._inner.defer_delivery(connection, **arguments)
        if arguments["outbox_id"] in self._poisoned:
            raise ValueError("synthetic-secret-detail")

    async def defer_job(self, connection: AsyncConnection[Any], **arguments: Any) -> None:
        await self._inner.defer_job(connection, **arguments)


def _dispatcher(harness: OutboxHarness, deferrer: JobDeferrer, batch_size: int) -> OutboxDispatcher:
    return OutboxDispatcher(
        harness.pool,
        deferrer,
        events=harness.events,
        subscribers=harness.subscribers,
        jobs=harness.jobs,
        batch_size=batch_size,
    )


def test_dispatcher_crash_before_commit_redispatches_without_a_second_effect(
    outbox_settings: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subscriber = RecordingSubscriber("tests.first")

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, subscribers=[subscriber]) as harness:
            event = await harness.emit(uuid4())

            # The batch dies after deferring the jobs and before its commit.
            with monkeypatch.context() as crash:
                crash.setattr(
                    dispatcher_module, "_MARK_DISPATCHED", "SELECT synthetic_dispatcher_crash()"
                )
                with pytest.raises(psycopg.errors.UndefinedFunction):
                    await harness.runtime.dispatcher.dispatch_batch()

            assert await harness.count("procrastinate_jobs") == 0
            assert (
                await harness.scalar(
                    "SELECT dispatched_at FROM outbox_events WHERE outbox_id = :id",
                    id=event.outbox_id,
                )
                is None
            )

            await harness.run_until_idle()

            assert len(await harness.effects()) == 1

    asyncio.run(scenario())
    assert sum(subscriber.attempts.values()) == 1


def test_row_that_cannot_be_deferred_is_dead_lettered_and_the_batch_continues(
    outbox_settings: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    first = RecordingSubscriber("tests.first")
    second = RecordingSubscriber("tests.second")

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, subscribers=[first, second]) as harness:
            poison = await harness.emit(uuid4())
            healthy = await harness.emit(uuid4())
            dispatcher = _dispatcher(
                harness,
                _PoisonDeferrer(
                    ProcrastinateJobDeferrer(harness.runtime.job_app), {poison.outbox_id}
                ),
                batch_size=10,
            )

            with caplog.at_level(logging.ERROR, logger=DISPATCHER_LOGGER):
                assert await dispatcher.dispatch_batch() == 2
            assert await dispatcher.dispatch_batch() == 0

            dead_letters = await harness.rows(
                "SELECT subscriber, outbox_id, name, attempts, last_error FROM outbox_dead_letters"
            )
            assert [tuple(row) for row in dead_letters] == [
                (DISPATCHER_SUBSCRIBER, poison.outbox_id, NOTE_CREATED, 0, "builtins.ValueError")
            ]
            # The poison row's own deferrals are undone, the other row keeps both of its jobs.
            queued = await harness.rows("SELECT args FROM procrastinate_jobs")
            assert {row.args["outbox_id"] for row in queued} == {str(healthy.outbox_id)}
            assert len(queued) == 2

            await harness.run_until_idle()
            assert sorted(effect.subscriber for effect in await harness.effects()) == [
                "tests.first",
                "tests.second",
            ]

    asyncio.run(scenario())

    errors = [record for record in caplog.records if record.name == DISPATCHER_LOGGER]
    assert len(errors) == 1
    assert "cause=builtins.ValueError" in errors[0].getMessage()
    assert "synthetic-secret-detail" not in errors[0].getMessage()


def test_batch_of_one_dispatches_everything_when_timestamps_are_inverted(
    outbox_settings: Any,
) -> None:
    subscriber = RecordingSubscriber("tests.first")

    async def scenario() -> None:
        async with OutboxHarness(
            outbox_settings, subscribers=[subscriber], batch_size=1
        ) as harness:
            aggregate_id = uuid4()
            other_aggregate_id = uuid4()
            for _ in range(3):
                await harness.emit(aggregate_id)
            await harness.emit(other_aggregate_id)
            # Later sequences carry earlier times, as with emitters whose clocks disagree.
            await harness.execute(
                "UPDATE outbox_events "
                "SET occurred_at = occurred_at - make_interval(hours => aggregate_seq::int) "
                "WHERE aggregate_id = :id",
                id=aggregate_id,
            )

            # Every poll claims a row it can dispatch: the head of an aggregate.
            dispatched = [await harness.runtime.dispatcher.dispatch_batch() for _ in range(5)]
            assert dispatched == [1, 1, 1, 1, 0]
            deferred = await harness.rows("SELECT args FROM procrastinate_jobs ORDER BY id")
            order = await harness.rows(
                "SELECT outbox_id, aggregate_seq FROM outbox_events WHERE aggregate_id = :id",
                id=aggregate_id,
            )
            seq_of = {str(row.outbox_id): row.aggregate_seq for row in order}
            assert [
                seq_of[row.args["outbox_id"]] for row in deferred if row.args["outbox_id"] in seq_of
            ] == [1, 2, 3]

            await harness.run_until_idle()

            effects = await harness.effects()
            assert [
                effect.aggregate_seq for effect in effects if effect.aggregate_id == aggregate_id
            ] == [1, 2, 3]
            assert len(effects) == 4

    asyncio.run(scenario())


def test_delivery_already_in_the_queue_is_not_deferred_twice(outbox_settings: Any) -> None:
    subscriber = RecordingSubscriber("tests.first")

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, subscribers=[subscriber]) as harness:
            event = await harness.emit(uuid4())
            assert await harness.runtime.dispatcher.dispatch_batch() == 1
            # The row looks undispatched again, as when the mark was lost.
            await harness.execute("UPDATE outbox_events SET dispatched_at = NULL")

            assert await harness.runtime.dispatcher.dispatch_batch() == 1

            jobs = await harness.rows("SELECT queueing_lock FROM procrastinate_jobs")
            assert [row.queueing_lock for row in jobs] == [
                delivery_queueing_lock(subscriber.name, event.outbox_id)
            ]
            await harness.run_until_idle()
            assert len(await harness.effects()) == 1

    asyncio.run(scenario())


class _BlockingDeferrer:
    """Holds the first deferral open so its dispatcher keeps its claim uncommitted."""

    def __init__(self, inner: JobDeferrer) -> None:
        self._inner = inner
        self.claimed = asyncio.Event()
        self.release = asyncio.Event()

    async def defer_delivery(self, connection: AsyncConnection[Any], **arguments: Any) -> None:
        self.claimed.set()
        await self.release.wait()
        await self._inner.defer_delivery(connection, **arguments)

    async def defer_job(
        self, connection: AsyncConnection[Any], **arguments: Any
    ) -> None:  # pragma: no cover
        await self._inner.defer_job(connection, **arguments)


def test_two_dispatchers_never_dispatch_the_same_row(outbox_settings: Any) -> None:
    subscriber = RecordingSubscriber("tests.first")

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, subscribers=[subscriber]) as harness:
            for _ in range(4):
                await harness.emit(uuid4())
            inner = ProcrastinateJobDeferrer(harness.runtime.job_app)
            blocking = _BlockingDeferrer(inner)
            slow = _dispatcher(harness, blocking, batch_size=2)
            fast = _dispatcher(harness, inner, batch_size=2)

            slow_batch = asyncio.create_task(slow.dispatch_batch())
            await asyncio.wait_for(blocking.claimed.wait(), timeout=10)
            # The second dispatcher skips the two locked rows instead of waiting for them.
            assert await asyncio.wait_for(fast.dispatch_batch(), timeout=10) == 2
            assert await asyncio.wait_for(fast.dispatch_batch(), timeout=10) == 0
            blocking.release.set()
            assert await asyncio.wait_for(slow_batch, timeout=10) == 2

            assert await harness.count("procrastinate_jobs") == 4
            assert (
                await harness.scalar(
                    "SELECT count(*) FROM outbox_events WHERE dispatched_at IS NULL"
                )
                == 0
            )
            await harness.run_until_idle()
            assert len(await harness.effects()) == 4

    asyncio.run(scenario())
    assert sorted(subscriber.attempts.values()) == [1, 1, 1, 1]


def test_later_event_waits_while_another_dispatcher_holds_the_earlier_one(
    outbox_settings: Any,
) -> None:
    subscriber = RecordingSubscriber("tests.first")

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, subscribers=[subscriber]) as harness:
            aggregate_id = uuid4()
            await harness.emit(aggregate_id)
            second = await harness.emit(aggregate_id)
            inner = ProcrastinateJobDeferrer(harness.runtime.job_app)
            blocking = _BlockingDeferrer(inner)
            slow = _dispatcher(harness, blocking, batch_size=1)
            fast = _dispatcher(harness, inner, batch_size=1)

            slow_batch = asyncio.create_task(slow.dispatch_batch())
            await asyncio.wait_for(blocking.claimed.wait(), timeout=10)
            # Deferring seq 2 first would let it run before seq 1.
            assert await asyncio.wait_for(fast.dispatch_batch(), timeout=10) == 0
            assert await harness.count("procrastinate_jobs") == 0
            blocking.release.set()
            assert await asyncio.wait_for(slow_batch, timeout=10) == 1
            assert await fast.dispatch_batch() == 1

            jobs = await harness.rows("SELECT args FROM procrastinate_jobs ORDER BY id")
            assert jobs[1].args["outbox_id"] == str(second.outbox_id)
            await harness.run_until_idle()
            assert [effect.aggregate_seq for effect in await harness.effects()] == [1, 2]

    asyncio.run(scenario())


def test_job_request_is_deferred_for_its_time_with_its_queueing_lock(
    outbox_settings: Any,
) -> None:
    async def scenario() -> None:
        async with OutboxHarness(outbox_settings) as harness:
            schedule_at = datetime.now(UTC) + timedelta(seconds=1.5)
            outbox_id = await harness.request_job(
                RECORD_JOB.name,
                args={"label": "scheduled"},
                schedule_at=schedule_at,
                queueing_lock="tests.record:note-1:v1",
            )
            stored = await harness.rows(
                "SELECT name, aggregate_type, aggregate_id, aggregate_seq FROM outbox_events"
            )
            assert [tuple(row) for row in stored] == [
                ("job:tests.record", JOB_REQUEST_AGGREGATE_TYPE, outbox_id, 1)
            ]

            assert await harness.runtime.dispatcher.dispatch_batch() == 1

            jobs = await harness.rows(
                "SELECT task_name, queueing_lock, scheduled_at, args, status::text "
                "FROM procrastinate_jobs"
            )
            assert [tuple(row) for row in jobs] == [
                (
                    RECORD_JOB.name,
                    "tests.record:note-1:v1",
                    schedule_at,
                    {"label": "scheduled", "outbox_id": str(outbox_id)},
                    "todo",
                )
            ]

            async def job_ran() -> bool:
                return len(await harness.effects("scheduled")) == 1

            await harness.run_until(job_ran)

            effect = (await harness.effects("scheduled"))[0]
            assert effect.created_at >= schedule_at

    asyncio.run(scenario())


def test_duplicate_job_request_is_dropped_while_the_first_is_queued(
    outbox_settings: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def scenario() -> None:
        async with OutboxHarness(outbox_settings) as harness:
            schedule_at = datetime.now(UTC) + timedelta(hours=1)
            for _ in range(2):
                await harness.request_job(
                    RECORD_JOB.name,
                    schedule_at=schedule_at,
                    queueing_lock="tests.record:note-1:v1",
                )
            await harness.request_job(
                RECORD_JOB.name,
                schedule_at=schedule_at,
                queueing_lock="tests.record:note-1:v2",
            )

            with caplog.at_level(logging.INFO, logger=DISPATCHER_LOGGER):
                assert await harness.runtime.dispatcher.dispatch_batch() == 3

            locks = await harness.rows(
                "SELECT queueing_lock FROM procrastinate_jobs ORDER BY queueing_lock"
            )
            assert [row.queueing_lock for row in locks] == [
                "tests.record:note-1:v1",
                "tests.record:note-1:v2",
            ]
            assert (
                await harness.scalar(
                    "SELECT count(*) FROM outbox_events WHERE dispatched_at IS NULL"
                )
                == 0
            )
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())

    dropped = [
        record
        for record in caplog.records
        if record.name == DISPATCHER_LOGGER and "outbox_job_request_dropped" in record.getMessage()
    ]
    assert [record.levelno for record in dropped] == [logging.INFO]
    assert "queueing_lock=tests.record:note-1:v1" in dropped[0].getMessage()


def test_unregistered_job_or_event_goes_to_dead_letters_and_dispatch_continues(
    outbox_settings: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    subscriber = RecordingSubscriber("tests.first")

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, subscribers=[subscriber]) as harness:
            unknown_job_id = await harness.request_job("tests.unknown")
            unknown_event_id = uuid4()
            await harness.execute(
                """
                INSERT INTO outbox_events (
                    outbox_id, name, version, occurred_at, aggregate_type, aggregate_id,
                    aggregate_seq, payload
                )
                VALUES (:id, 'tests.note.removed', 1, now(), 'note', :aggregate_id, 1, '{}')
                """,
                id=unknown_event_id,
                aggregate_id=uuid4(),
            )
            known = await harness.emit(uuid4())

            with caplog.at_level(logging.ERROR, logger=DISPATCHER_LOGGER):
                await harness.run_until_idle()

            dead_letters = await harness.rows(
                "SELECT subscriber, outbox_id, name, attempts, last_error "
                "FROM outbox_dead_letters ORDER BY name"
            )
            assert [tuple(row) for row in dead_letters] == [
                (
                    DISPATCHER_SUBSCRIBER,
                    unknown_job_id,
                    "job:tests.unknown",
                    0,
                    "job tests.unknown is not registered",
                ),
                (
                    DISPATCHER_SUBSCRIBER,
                    unknown_event_id,
                    "tests.note.removed",
                    0,
                    "event tests.note.removed v1 is not registered",
                ),
            ]
            assert [effect.outbox_id for effect in await harness.effects()] == [known.outbox_id]

    asyncio.run(scenario())

    errors = [
        record.getMessage()
        for record in caplog.records
        if record.name == DISPATCHER_LOGGER and record.levelno == logging.ERROR
    ]
    assert len(errors) == 2
    assert all("outbox_row_dead_lettered outbox_id=" in message for message in errors)


def test_job_of_a_dead_worker_is_put_back_and_delivered(outbox_settings: Any) -> None:
    subscriber = RecordingSubscriber("tests.first")

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, subscribers=[subscriber]) as harness:
            await harness.emit(uuid4())
            assert await harness.runtime.dispatcher.dispatch_batch() == 1
            # A worker took the job and died: the job stays `doing` with no live worker.
            await harness.execute("UPDATE procrastinate_jobs SET status = 'doing'")

            assert await retry_stalled_jobs(harness.runtime.job_app) == 1

            assert await harness.scalar("SELECT status::text FROM procrastinate_jobs") == "todo"
            await harness.run_until_idle()
            assert len(await harness.effects()) == 1

    asyncio.run(scenario())


async def _insert_idempotency_key(
    harness: OutboxHarness, *, key: UUID, expires_at: datetime
) -> None:
    await harness.execute(
        """
        INSERT INTO idempotency_keys (
            scope, principal_id, key, request_hash, state, created_at, expires_at
        )
        VALUES ('tests_scope', :principal_id, :key, 'hash', 'in_progress', :created_at, :expires_at)
        """,
        principal_id=uuid4(),
        key=key,
        created_at=expires_at - timedelta(days=7),
        expires_at=expires_at,
    )


def test_purge_job_deletes_only_expired_idempotency_keys(outbox_settings: Any) -> None:
    expired_key = uuid4()
    live_key = uuid4()

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, jobs=[PURGE_IDEMPOTENCY_KEYS_JOB]) as harness:
            now = datetime.now(UTC)
            await _insert_idempotency_key(
                harness, key=expired_key, expires_at=now - timedelta(seconds=1)
            )
            await _insert_idempotency_key(harness, key=live_key, expires_at=now + timedelta(days=1))

            job_id = await defer_job_now(
                harness.runtime.job_app, harness.jobs, PURGE_IDEMPOTENCY_KEYS_JOB_NAME
            )
            assert job_id > 0
            await harness.run_until_idle()

            remaining = await harness.rows("SELECT key FROM idempotency_keys")
            assert [row.key for row in remaining] == [live_key]

            with pytest.raises(UnknownJobError, match="Unknown job 'tests.nothing'. Known jobs: "):
                await defer_job_now(harness.runtime.job_app, harness.jobs, "tests.nothing")

    asyncio.run(scenario())


def test_worker_declares_the_purge_jobs_as_daily_periodic_jobs(outbox_settings: Any) -> None:
    from app.worker import build_runtime

    runtime = build_runtime(outbox_settings)

    periodic = {
        periodic_task.task.name: periodic_task.cron
        for periodic_task in runtime.job_app.periodic_registry.periodic_tasks.values()
    }
    assert periodic == {
        PURGE_IDEMPOTENCY_KEYS_JOB_NAME: PURGE_IDEMPOTENCY_KEYS_CRON,
        PURGE_ACTIVITY_DAYS_JOB_NAME: PURGE_ACTIVITY_DAYS_CRON,
        PURGE_EXPIRED_SESSIONS_JOB_NAME: PURGE_EXPIRED_SESSIONS_CRON,
        EXPIRE_DATA_EXPORTS_JOB_NAME: EXPIRE_DATA_EXPORTS_CRON,
        EXPIRE_IDENTITY_FLAGS_JOB_NAME: EXPIRE_IDENTITY_FLAGS_CRON,
        PROCESS_ACCOUNT_DELETIONS_JOB_NAME: PROCESS_ACCOUNT_DELETIONS_CRON,
        RELEASE_HELD_SCOPES_JOB_NAME: RELEASE_HELD_SCOPES_CRON,
        ACTIVATE_DUE_VERSIONS_JOB_NAME: ACTIVATE_DUE_VERSIONS_CRON,
        EXPIRE_STAFF_SETUP_TOKENS_JOB_NAME: EXPIRE_STAFF_SETUP_TOKENS_CRON,
        CLOSE_ANSWERED_CASES_JOB_NAME: CLOSE_ANSWERED_CASES_CRON,
        PURGE_ABANDONED_UPLOADS_JOB_NAME: PURGE_ABANDONED_UPLOADS_CRON,
        PURGE_ORPHANS_JOB_NAME: PURGE_ORPHANS_CRON,
        PURGE_REMOVED_JOB_NAME: PURGE_REMOVED_CRON,
        DISPATCH_MODERATION_ACTIONS_JOB_NAME: DISPATCH_MODERATION_ACTIONS_CRON,
        EXPIRE_AUTOMATED_DECISIONS_JOB_NAME: EXPIRE_AUTOMATED_DECISIONS_CRON,
        FINALIZE_PHOTO_DECISIONS_JOB_NAME: FINALIZE_PHOTO_DECISIONS_CRON,
        FLAG_CASE_DEADLINES_JOB_NAME: FLAG_CASE_DEADLINES_CRON,
        PURGE_RETAINED_CASES_JOB_NAME: PURGE_RETAINED_CASES_CRON,
        PURGE_ACCESS_LOG_JOB_NAME: PURGE_ACCESS_LOG_CRON,
        VERIFY_CHAIN_JOB_NAME: VERIFY_CHAIN_CRON,
        AUTO_APPROVE_OVERDUE_REVIEWS_JOB_NAME: AUTO_APPROVE_OVERDUE_REVIEWS_CRON,
        EMIT_STARTED_JOB_NAME: EMIT_STARTED_CRON,
        COMPLETE_FINISHED_JOB_NAME: COMPLETE_FINISHED_CRON,
        PURGE_COMPLETED_JOB_NAME: PURGE_COMPLETED_CRON,
        "participations.sweep_event_starts": "* * * * *",
        "attendances.sweep": "*/5 * * * *",
        "notifications.retry_deliveries": "* * * * *",
        "notifications.release_quiet_hours": "* * * * *",
        "notifications.fire_check_off_reminders": "* * * * *",
        "notifications.send_marketing_recommendations": "0 6 * * 1",
        "notifications.purge_expired": "0 22 * * *",
        "notifications.purge_stale_staff_push_tokens": "15 22 * * *",
        "chats.close_chats": "* * * * *",
        "analytics.count_kz_users": "15 19 * * *",
        "plans.sweep_reminders": "* * * * *",
        "analytics.recalculate_metrics": "30 22 * * *",
        "incidents.flag_deadlines": "*/15 * * * *",
        "incidents.erase_notice_recipients": "45 22 * * *",
    }
    assert PURGE_IDEMPOTENCY_KEYS_JOB_NAME in runtime.job_app.tasks
    assert PURGE_ACTIVITY_DAYS_JOB_NAME in runtime.job_app.tasks
    assert PURGE_EXPIRED_SESSIONS_JOB_NAME in runtime.job_app.tasks


def test_run_job_command_reports_an_unknown_job(
    outbox_settings: Any,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from app.worker import _run_job

    assert asyncio.run(_run_job(outbox_settings, "tests.nothing")) == 2
    assert "Unknown job 'tests.nothing'" in capsys.readouterr().err

    assert asyncio.run(_run_job(outbox_settings, PURGE_IDEMPOTENCY_KEYS_JOB_NAME)) == 0
    assert "queued" in capsys.readouterr().out


def test_ids_and_times_in_a_payload_reach_the_subscriber_as_text(outbox_settings: Any) -> None:
    subscriber = RecordingSubscriber("tests.first")
    note_id = uuid4()
    changed_at = datetime(2026, 11, 24, 18, 30, tzinfo=timezone(timedelta(hours=5)))

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, subscribers=[subscriber]) as harness:
            envelope = await harness.emit(
                note_id,
                payload={
                    "note_id": note_id,
                    "changed_at": changed_at,
                    "due_on": date(2026, 12, 1),
                    "editor_ids": [note_id],
                    "meta": {"pinned": True, "weight": 2},
                },
            )
            expected = {
                "note_id": str(note_id),
                "changed_at": "2026-11-24T13:30:00+00:00",
                "due_on": "2026-12-01",
                "editor_ids": [str(note_id)],
                "meta": {"pinned": True, "weight": 2},
            }
            assert envelope.payload == expected

            await harness.run_until_idle()

            assert subscriber.payloads == [expected]
            with pytest.raises(InvalidPayloadError, match="payload of tests.note.created.raw"):
                await harness.emit(note_id, payload={"raw": b"bytes"})
            with pytest.raises(InvalidPayloadError, match="without a time zone"):
                await harness.emit(note_id, payload={"at": datetime(2026, 1, 1)})
            assert await harness.count("outbox_events") == 1

    asyncio.run(scenario())


def test_ids_and_times_in_job_args_reach_the_job_as_text(outbox_settings: Any) -> None:
    received: list[dict[str, Any]] = []
    note_id = uuid4()
    remind_at = datetime(2026, 11, 24, 13, 30, tzinfo=UTC)

    async def capture(_session: AsyncSession, args: Any) -> None:
        received.append(dict(args))

    async def scenario() -> None:
        async with OutboxHarness(
            outbox_settings, jobs=[JobDefinition(name="tests.capture", handler=capture)]
        ) as harness:
            await harness.request_job(
                "tests.capture", args={"note_id": note_id, "remind_at": remind_at}
            )

            await harness.run_until_idle()

            for args, message in [
                ({"timestamp": 1}, "reserved args key 'timestamp'"),
                ({"outbox_id": "x"}, "reserved args key 'outbox_id'"),
                ({"not-an-identifier": 1}, "is not an identifier"),
            ]:
                with pytest.raises(InvalidJobRequestError, match=message):
                    await harness.request_job("tests.capture", args=args)
            with pytest.raises(InvalidPayloadError, match="args of tests.capture.raw"):
                await harness.request_job("tests.capture", args={"raw": object()})
            assert await harness.count("outbox_events") == 1

    asyncio.run(scenario())

    assert received == [{"note_id": str(note_id), "remind_at": "2026-11-24T13:30:00+00:00"}]


def test_failing_requested_job_is_retried_then_dead_lettered_by_name(
    outbox_settings: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    runs: list[int] = []

    async def fail(_session: AsyncSession, _args: Any) -> None:
        runs.append(len(runs) + 1)
        raise RuntimeError("synthetic-secret-detail")

    failing = JobDefinition(name="tests.failing", handler=fail)
    requested: list[UUID] = []

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, jobs=[failing, RECORD_JOB]) as harness:
            requested.append(await harness.request_job(failing.name))
            await harness.request_job(RECORD_JOB.name, args={"label": "healthy"})

            with caplog.at_level(logging.ERROR, logger=JOBS_LOGGER):
                await harness.run_until_idle(timeout=60.0)
                await harness.run_for(0.5)

            dead_letters = await harness.rows(
                "SELECT subscriber, outbox_id, name, attempts, last_error FROM outbox_dead_letters"
            )
            assert [tuple(row) for row in dead_letters] == [
                (
                    failing.name,
                    requested[0],
                    "job:tests.failing",
                    MAX_ATTEMPTS,
                    "builtins.RuntimeError",
                )
            ]
            jobs = await harness.rows(
                "SELECT task_name, status::text, attempts FROM procrastinate_jobs"
            )
            assert [tuple(row) for row in jobs] == [(failing.name, "failed", MAX_ATTEMPTS)]
            assert len(await harness.effects("healthy")) == 1

    asyncio.run(scenario())

    assert runs == list(range(1, MAX_ATTEMPTS + 1))
    errors = [
        record.getMessage()
        for record in caplog.records
        if record.name == JOBS_LOGGER and record.levelno == logging.ERROR
    ]
    assert len(errors) == 1
    assert "job_failed_permanently job=tests.failing" in errors[0]
    assert f"outbox_id={requested[0]}" in errors[0]
    assert "synthetic-secret-detail" not in errors[0]


def test_failing_job_run_without_a_request_ends_failed_with_an_error_log(
    outbox_settings: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def fail(_session: AsyncSession, _args: Any) -> None:
        raise RuntimeError("synthetic failure")

    failing = JobDefinition(name="tests.failing", handler=fail)

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, jobs=[failing], max_attempts=3) as harness:
            await defer_job_now(harness.runtime.job_app, harness.jobs, failing.name)

            with caplog.at_level(logging.ERROR, logger=JOBS_LOGGER):
                await harness.run_until_idle()

            jobs = await harness.rows("SELECT status::text, attempts FROM procrastinate_jobs")
            assert [tuple(row) for row in jobs] == [("failed", 3)]
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())

    errors = [record.getMessage() for record in caplog.records if record.name == JOBS_LOGGER]
    assert len(errors) == 1
    assert "job_failed_permanently job=tests.failing outbox_id=None attempts=3" in errors[0]


def test_job_past_its_attempt_limit_is_closed_without_running_the_effect(
    outbox_settings: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    subscriber = RecordingSubscriber("tests.first")

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, subscribers=[subscriber]) as harness:
            delivery = EventDelivery(harness.session_maker, harness.subscribers)
            delivered = await harness.emit(uuid4())
            interrupted = await harness.emit(uuid4())
            await harness.run_until_idle()
            await harness.execute(
                "DELETE FROM event_inbox WHERE outbox_id = :id", id=interrupted.outbox_id
            )
            attempts_before = dict(subscriber.attempts)

            with caplog.at_level(logging.ERROR, logger=DELIVERY_LOGGER):
                # The effect is committed: the late run has nothing to record.
                assert (
                    await delivery.deliver(
                        subscriber=subscriber.name,
                        outbox_id=delivered.outbox_id,
                        event_name=delivered.name,
                        previous_attempts=MAX_ATTEMPTS,
                    )
                    is DeliveryOutcome.DUPLICATE
                )
                assert await harness.count("outbox_dead_letters") == 0
                assert [
                    record
                    for record in caplog.records
                    if record.name == DELIVERY_LOGGER and record.levelno >= logging.ERROR
                ] == []

                # No committed effect: the dead letter is owed, the effect is not run again.
                assert (
                    await delivery.deliver(
                        subscriber=subscriber.name,
                        outbox_id=interrupted.outbox_id,
                        event_name=interrupted.name,
                        previous_attempts=MAX_ATTEMPTS + 1,
                    )
                    is DeliveryOutcome.DEAD_LETTERED
                )

            dead_letters = await harness.rows(
                "SELECT subscriber, outbox_id, attempts, last_error FROM outbox_dead_letters"
            )
            assert [tuple(row) for row in dead_letters] == [
                (subscriber.name, interrupted.outbox_id, MAX_ATTEMPTS + 1, ATTEMPT_LIMIT_REASON)
            ]
            assert subscriber.attempts == attempts_before

    asyncio.run(scenario())

    errors = [record.getMessage() for record in caplog.records if record.name == DELIVERY_LOGGER]
    assert len(errors) == 1
    assert f"cause={ATTEMPT_LIMIT_REASON}" in errors[0]


def test_delivery_no_retry_can_fix_is_dead_lettered_on_the_first_attempt(
    outbox_settings: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    subscriber = RecordingSubscriber("tests.first")

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, subscribers=[subscriber]) as harness:
            delivery = EventDelivery(harness.session_maker, harness.subscribers)
            event = await harness.emit(uuid4())
            missing_id = uuid4()

            with caplog.at_level(logging.ERROR, logger=DELIVERY_LOGGER):
                outcomes = [
                    await delivery.deliver(
                        subscriber="tests.removed",
                        outbox_id=event.outbox_id,
                        event_name=event.name,
                        previous_attempts=0,
                    ),
                    await delivery.deliver(
                        subscriber=subscriber.name,
                        outbox_id=missing_id,
                        event_name=NOTE_CREATED,
                        previous_attempts=0,
                    ),
                ]

            assert outcomes == [DeliveryOutcome.DEAD_LETTERED] * 2
            dead_letters = await harness.rows(
                "SELECT subscriber, outbox_id, attempts, last_error FROM outbox_dead_letters "
                "ORDER BY subscriber"
            )
            assert [tuple(row) for row in dead_letters] == [
                (
                    subscriber.name,
                    missing_id,
                    1,
                    "app.core.outbox.delivery.OutboxEventNotFoundError",
                ),
                (
                    "tests.removed",
                    event.outbox_id,
                    1,
                    "app.core.outbox.delivery.SubscriberNotRegisteredError",
                ),
            ]

    asyncio.run(scenario())

    assert subscriber.attempts == {}
    assert len([record for record in caplog.records if record.name == DELIVERY_LOGGER]) == 2


def test_dead_letter_error_is_logged_only_after_the_dead_letter_is_written(
    outbox_settings: Any,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subscriber = RecordingSubscriber("tests.first", fails=_always_fails)

    async def refuse_write(*_arguments: Any, **_options: Any) -> None:
        raise ConnectionError("synthetic dead-letter write failure")

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, subscribers=[subscriber]) as harness:
            delivery = EventDelivery(harness.session_maker, harness.subscribers)
            event = await harness.emit(uuid4())
            monkeypatch.setattr(delivery_module, "write_dead_letter", refuse_write)

            with (
                caplog.at_level(logging.ERROR, logger=DELIVERY_LOGGER),
                pytest.raises(ConnectionError),
            ):
                await delivery.deliver(
                    subscriber=subscriber.name,
                    outbox_id=event.outbox_id,
                    event_name=event.name,
                    previous_attempts=MAX_ATTEMPTS - 1,
                )

            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())

    assert [record for record in caplog.records if record.name == DELIVERY_LOGGER] == []


def test_periodic_tick_runs_the_purge_job(outbox_settings: Any) -> None:
    expired_key = uuid4()

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, jobs=[PURGE_IDEMPOTENCY_KEYS_JOB]) as harness:
            await _insert_idempotency_key(
                harness, key=expired_key, expires_at=datetime.now(UTC) - timedelta(seconds=1)
            )
            # What the periodic deferrer queues on a tick of the cron schedule.
            await harness.runtime.job_app.tasks[PURGE_IDEMPOTENCY_KEYS_JOB_NAME].defer_async(
                timestamp=1795467600
            )

            await harness.run_until_idle()

            assert await harness.count("idempotency_keys") == 0
            assert await harness.count("procrastinate_jobs") == 0

    asyncio.run(scenario())


def test_heartbeat_is_replaced_by_a_fresh_one_while_the_worker_runs(
    outbox_settings: Any,
    tmp_path: Path,
) -> None:
    heartbeat = tmp_path / "heartbeat"
    heartbeat.touch()
    stale = time.time() - 3600
    os.utime(heartbeat, (stale, stale))

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, heartbeat_path=heartbeat) as harness:
            assert not heartbeat_is_fresh(heartbeat)

            async def beating() -> bool:
                return heartbeat_is_fresh(heartbeat)

            await harness.run_until(beating)

    asyncio.run(scenario())

    assert heartbeat.stat().st_mtime > stale + 3000


def test_worker_loop_puts_back_the_job_of_a_dead_worker(outbox_settings: Any) -> None:
    subscriber = RecordingSubscriber("tests.first")

    async def scenario() -> None:
        async with OutboxHarness(
            outbox_settings,
            subscribers=[subscriber],
            stalled_check_interval_seconds=0.2,
        ) as harness:
            await harness.emit(uuid4())
            assert await harness.runtime.dispatcher.dispatch_batch() == 1
            await harness.execute("UPDATE procrastinate_jobs SET status = 'doing'")

            await harness.run_until_idle()

            assert len(await harness.effects()) == 1

    asyncio.run(scenario())


def test_worker_keeps_dispatching_after_a_failed_batch(
    outbox_settings: Any,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    subscriber = RecordingSubscriber("tests.first")

    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, subscribers=[subscriber]) as harness:
            dispatcher = harness.runtime.dispatcher
            dispatch = dispatcher.dispatch_batch
            calls = 0

            async def fail_first() -> int:
                nonlocal calls
                calls += 1
                if calls == 1:
                    raise ConnectionError("synthetic database outage")
                return await dispatch()

            monkeypatch.setattr(dispatcher, "dispatch_batch", fail_first)
            await harness.emit(uuid4())

            with caplog.at_level(logging.ERROR, logger=WORKER_LOGGER):
                await harness.run_until_idle()

            assert calls >= 2
            assert len(await harness.effects()) == 1

    asyncio.run(scenario())

    failures = [record for record in caplog.records if record.name == WORKER_LOGGER]
    assert [record.getMessage() for record in failures] == [
        "outbox_dispatch_failed dependency=postgresql"
    ]


def _cron_job() -> JobDefinition:
    return JobDefinition(name="tests.cron", handler=record_job_effect, cron="* * * * *")


def test_harness_does_not_defer_periodic_jobs_on_start(outbox_settings: Any) -> None:
    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, jobs=[_cron_job()]) as harness:
            await harness.run_for(0.5)

            assert await harness.effects() == []

    asyncio.run(scenario())


def test_harness_keeps_the_cron_of_a_job_when_periodic_is_requested(
    outbox_settings: Any,
) -> None:
    async def scenario() -> None:
        async with OutboxHarness(outbox_settings, jobs=[_cron_job()], periodic=True) as harness:
            assert {
                task.task.name
                for task in harness.runtime.job_app.periodic_registry.periodic_tasks.values()
            } == {"tests.cron"}

    asyncio.run(scenario())
