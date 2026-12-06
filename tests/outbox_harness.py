import asyncio
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import replace
from datetime import datetime
from types import TracebackType
from typing import Any
from uuid import UUID

from procrastinate import PsycopgConnector
from psycopg_pool import AsyncConnectionPool
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.envelope import DomainEvent, EventDefinition, EventEnvelope
from app.common.events.jobs import JobDefinition, JobRequest
from app.common.events.registry import EventRegistry, JobRegistry, SubscriberRegistry
from app.common.events.subscriber import Subscriber
from app.core.database import create_engine, create_session_maker
from app.core.outbox.store import OutboxStore
from app.worker import WorkerOptions, WorkerRuntime

NOTE_CREATED = "tests.note.created"
NOTE_CHANGED = "tests.note.changed"
TEST_EVENTS = EventRegistry.build(
    {"tests": (EventDefinition(NOTE_CREATED), EventDefinition(NOTE_CHANGED))}
)
EFFECTS_TABLE = "tests_outbox_effects"
CREATE_EFFECTS_TABLE = f"""
    CREATE TABLE {EFFECTS_TABLE} (
        position bigserial PRIMARY KEY,
        subscriber text NOT NULL,
        outbox_id uuid,
        aggregate_id uuid,
        aggregate_seq bigint,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp()
    )
"""
DROP_EFFECTS_TABLE = f"DROP TABLE IF EXISTS {EFFECTS_TABLE}"
_INSERT_EFFECT = text(
    f"""
    INSERT INTO {EFFECTS_TABLE} (subscriber, outbox_id, aggregate_id, aggregate_seq)
    VALUES (:subscriber, :outbox_id, :aggregate_id, :aggregate_seq)
    """
)

FailureRule = Callable[[EventEnvelope, int], bool]


class SyntheticSubscriberError(RuntimeError):
    pass


def never_fails(_event: EventEnvelope, _attempt: int) -> bool:
    return False


class RecordingSubscriber(Subscriber):
    """Test-only subscriber: its effect is one row in the effects table.

    `fails(event, attempt)` decides whether the attempt (1-based, per event) raises after the
    effect row is written, so a failed attempt also proves the effect is rolled back.
    """

    def __init__(
        self,
        name: str,
        *,
        event_name: str = NOTE_CREATED,
        fails: FailureRule = never_fails,
    ) -> None:
        self.name = name
        self.event_name = event_name
        self._fails = fails
        self.attempts: dict[UUID, int] = {}
        self.seen: list[int] = []
        self.payloads: list[Mapping[str, Any]] = []

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        attempt = self.attempts.get(event.outbox_id, 0) + 1
        self.attempts[event.outbox_id] = attempt
        self.seen.append(event.aggregate_seq)
        self.payloads.append(event.payload)
        await session.execute(
            _INSERT_EFFECT,
            {
                "subscriber": self.name,
                "outbox_id": event.outbox_id,
                "aggregate_id": event.aggregate_id,
                "aggregate_seq": event.aggregate_seq,
            },
        )
        if self._fails(event, attempt):
            raise SyntheticSubscriberError(f"synthetic failure of {self.name}")


async def record_job_effect(session: AsyncSession, args: Mapping[str, Any]) -> None:
    await session.execute(
        _INSERT_EFFECT,
        {
            "subscriber": str(args.get("label", "job")),
            "outbox_id": None,
            "aggregate_id": None,
            "aggregate_seq": None,
        },
    )


RECORD_JOB = JobDefinition(name="tests.record", handler=record_job_effect)


class OutboxHarness:
    """A real worker runtime on the integration database, with test-only registrations."""

    def __init__(
        self,
        settings: Any,
        *,
        subscribers: Iterable[Subscriber] = (),
        jobs: Iterable[JobDefinition] = (RECORD_JOB,),
        events: EventRegistry = TEST_EVENTS,
        periodic: bool = False,
        **options: Any,
    ) -> None:
        self.events = events
        self.subscribers = SubscriberRegistry.build(subscribers, events)
        # A test starts its jobs itself (`defer_job_now`). The worker would otherwise defer, on
        # start, every periodic job whose tick passed less than procrastinate's `max_delay`
        # (10 minutes) ago, and again at each tick during the run: an unrelated job would run
        # in the middle of a test, on a clock set to that tick, whenever the run starts shortly
        # after a quarter hour or a minute boundary. `periodic=True` keeps the cron.
        self.jobs = JobRegistry.build(job if periodic else replace(job, cron=None) for job in jobs)
        self._engine = create_engine(
            settings.database_url_async,
            connect_timeout=settings.database_connect_timeout,
        )
        self.session_maker = create_session_maker(self._engine)
        worker_options: dict[str, Any] = {
            "concurrency": 4,
            "poll_interval_seconds": 0.05,
            "batch_size": 50,
            "retry_base_seconds": 0.01,
            "retry_max_seconds": 0.05,
            "fetch_job_polling_interval": 0.1,
            "stalled_check_interval_seconds": 3600.0,
            "install_signal_handlers": False,
            "heartbeat_path": None,
        }
        worker_options.update(options)
        self.runtime = WorkerRuntime(
            database_url=settings.database_url,
            database_url_async=settings.database_url_async,
            connect_timeout=settings.database_connect_timeout,
            events=events,
            subscribers=self.subscribers,
            jobs=self.jobs,
            options=replace(WorkerOptions.from_settings(settings), **worker_options),
        )

    async def __aenter__(self) -> OutboxHarness:
        await self.runtime.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.runtime.__aexit__(exc_type, exc, traceback)
        await self._engine.dispose()

    @property
    def pool(self) -> AsyncConnectionPool[Any]:
        connector = self.runtime.job_app.connector
        assert isinstance(connector, PsycopgConnector)
        return connector.pool

    async def emit(
        self,
        aggregate_id: UUID,
        *,
        name: str = NOTE_CREATED,
        payload: Mapping[str, Any] | None = None,
        version: int = 1,
        commit: bool = True,
    ) -> EventEnvelope:
        async with self.session_maker() as session:
            envelope = await OutboxStore(session, self.events).emit(
                DomainEvent(
                    name=name, aggregate_id=aggregate_id, payload=payload or {}, version=version
                )
            )
            if commit:
                await session.commit()
            else:
                await session.rollback()
            return envelope

    async def request_job(
        self,
        job_name: str,
        *,
        args: Mapping[str, Any] | None = None,
        schedule_at: datetime | None = None,
        queueing_lock: str | None = None,
    ) -> UUID:
        async with self.session_maker() as session:
            outbox_id = await OutboxStore(session, self.events).request_job(
                JobRequest(
                    job_name=job_name,
                    args=args or {},
                    schedule_at=schedule_at,
                    queueing_lock=queueing_lock,
                )
            )
            await session.commit()
            return outbox_id

    async def rows(self, statement: str, **parameters: Any) -> list[Any]:
        async with self.session_maker() as session:
            return list((await session.execute(text(statement), parameters)).all())

    async def scalar(self, statement: str, **parameters: Any) -> Any:
        async with self.session_maker() as session:
            return await session.scalar(text(statement), parameters)

    async def execute(self, statement: str, **parameters: Any) -> None:
        async with self.session_maker() as session:
            await session.execute(text(statement), parameters)
            await session.commit()

    async def effects(self, subscriber: str | None = None) -> list[Any]:
        return await self.rows(
            f"""
            SELECT subscriber, outbox_id, aggregate_id, aggregate_seq, created_at
            FROM {EFFECTS_TABLE}
            WHERE CAST(:subscriber AS text) IS NULL OR subscriber = :subscriber
            ORDER BY position
            """,
            subscriber=subscriber,
        )

    async def count(self, table: str) -> int:
        return int(await self.scalar(f"SELECT count(*) FROM {table}"))

    async def queue_is_idle(self) -> bool:
        """No undispatched outbox row and no job waiting or running."""
        undispatched = await self.scalar(
            "SELECT count(*) FROM outbox_events WHERE dispatched_at IS NULL"
        )
        active = await self.scalar(
            "SELECT count(*) FROM procrastinate_jobs WHERE status IN ('todo', 'doing')"
        )
        return undispatched == 0 and active == 0

    async def run_until(
        self,
        condition: Callable[[], Awaitable[bool]],
        *,
        timeout: float = 30.0,
    ) -> None:
        """Run the dispatcher and the job worker until `condition` holds."""
        worker = asyncio.create_task(self.runtime.run())
        try:
            async with asyncio.timeout(timeout):
                while not await condition():
                    if worker.done():
                        worker.result()
                        raise AssertionError("the worker stopped before the condition held")
                    await asyncio.sleep(0.05)
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    async def run_until_idle(self, *, timeout: float = 30.0) -> None:
        await self.run_until(self.queue_is_idle, timeout=timeout)

    async def run_for(self, seconds: float) -> None:
        deadline = asyncio.get_running_loop().time() + seconds

        async def elapsed() -> bool:
            return asyncio.get_running_loop().time() >= deadline

        await self.run_until(elapsed, timeout=seconds + 30.0)
