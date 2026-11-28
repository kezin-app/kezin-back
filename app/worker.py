"""The worker process: outbox dispatcher and procrastinate worker (AD-4, AD-5).

`python -m app.worker` runs it. Jobs are registered here and nowhere else; subscribers and
events come from the composition root in `app/core/dependencies.py`.
"""

import argparse
import asyncio
import logging
import sys
import time
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType

from procrastinate import App, PsycopgConnector
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.common.events.jobs import JobDefinition
from app.common.events.registry import EventRegistry, JobRegistry, SubscriberRegistry
from app.common.idempotency.purge import PURGE_IDEMPOTENCY_KEYS_JOB
from app.core.config import Settings, get_settings
from app.core.database import create_engine, create_session_maker
from app.core.dependencies import (
    build_event_registry,
    build_export_providers,
    build_module_jobs,
    build_subscriber_registry,
)
from app.core.jobs import (
    STALLED_WORKER_SECONDS,
    BackoffRetryStrategy,
    JobRunner,
    ProcrastinateJobDeferrer,
    UnknownJobError,
    build_job_app,
    defer_job_now,
    register_delivery_task,
    register_jobs,
    retry_stalled_jobs,
)
from app.core.logging import configure_logging
from app.core.outbox.delivery import (
    MAX_ATTEMPTS,
    RETRY_BASE_SECONDS,
    RETRY_MAX_SECONDS,
    EventDelivery,
)
from app.core.outbox.dispatcher import OutboxDispatcher
from app.core.redis import close_worker_redis

logger = logging.getLogger("app.worker")

# Every job of the worker, each declared once in its owner's package.
JOBS: tuple[JobDefinition, ...] = (PURGE_IDEMPOTENCY_KEYS_JOB, *build_module_jobs())

HEARTBEAT_PATH = Path("/tmp/kezin-worker-heartbeat")
HEARTBEAT_MAX_AGE_SECONDS = 30.0
# psycopg connections the worker needs besides one per running job: the dispatcher, the
# stalled-job recovery, the worker's own heartbeat and one spare.
_RESERVED_QUEUE_CONNECTIONS = 4


def build_job_registry(definitions: Sequence[JobDefinition] | None = None) -> JobRegistry:
    return JobRegistry.build(JOBS if definitions is None else definitions)


@dataclass(frozen=True)
class WorkerOptions:
    """How the worker runs. The first three come from settings and have no second default."""

    concurrency: int
    poll_interval_seconds: float
    batch_size: int
    max_attempts: int = MAX_ATTEMPTS
    retry_base_seconds: float = RETRY_BASE_SECONDS
    retry_max_seconds: float = RETRY_MAX_SECONDS
    fetch_job_polling_interval: float = 5.0
    stalled_check_interval_seconds: float = STALLED_WORKER_SECONDS
    install_signal_handlers: bool = True
    heartbeat_path: Path | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> WorkerOptions:
        return cls(
            concurrency=settings.worker_concurrency,
            poll_interval_seconds=settings.outbox_poll_interval_seconds,
            batch_size=settings.outbox_batch_size,
            heartbeat_path=HEARTBEAT_PATH,
        )


class WorkerRuntime:
    """Owns the worker's connections and runs its loops.

    Use it as an async context manager; `run` returns when the procrastinate worker stops (a
    signal) or when the task is cancelled.
    """

    def __init__(
        self,
        *,
        database_url: str,
        database_url_async: str,
        connect_timeout: float,
        events: EventRegistry,
        subscribers: SubscriberRegistry,
        jobs: JobRegistry,
        options: WorkerOptions,
    ) -> None:
        self._options = options
        self._jobs = jobs
        # One SQLAlchemy connection per job that can run at once; the psycopg pool of the job
        # queue is sized next to it. Together: 2 x concurrency + 4, plus one LISTEN connection.
        self._engine: AsyncEngine = create_engine(
            database_url_async,
            connect_timeout=connect_timeout,
            pool_size=options.concurrency,
        )
        session_maker: async_sessionmaker[AsyncSession] = create_session_maker(self._engine)
        self.job_app: App = build_job_app(
            database_url,
            max_connections=options.concurrency + _RESERVED_QUEUE_CONNECTIONS,
        )
        register_delivery_task(
            self.job_app,
            EventDelivery(
                session_maker,
                subscribers,
                max_attempts=options.max_attempts,
            ),
            BackoffRetryStrategy(
                base_seconds=options.retry_base_seconds,
                max_seconds=options.retry_max_seconds,
            ),
        )
        register_jobs(
            self.job_app,
            jobs,
            JobRunner(session_maker, max_attempts=options.max_attempts),
            BackoffRetryStrategy(
                base_seconds=options.retry_base_seconds,
                max_seconds=options.retry_max_seconds,
                max_attempts=options.max_attempts,
            ),
        )
        self._events = events
        self._subscribers = subscribers
        self._dispatcher: OutboxDispatcher | None = None
        self._job_worker: asyncio.Task[None] | None = None

    @property
    def dispatcher(self) -> OutboxDispatcher:
        if self._dispatcher is None:
            raise RuntimeError("the worker runtime is not open")
        return self._dispatcher

    async def __aenter__(self) -> WorkerRuntime:
        await self.job_app.open_async()
        self._dispatcher = self.new_dispatcher()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._dispatcher = None
        try:
            await self.job_app.close_async()
        finally:
            try:
                await self._engine.dispose()
            finally:
                # The Redis client the jobs and subscribers share (`app/core/redis.py`).
                await close_worker_redis()

    def new_dispatcher(self) -> OutboxDispatcher:
        connector = self.job_app.connector
        if not isinstance(connector, PsycopgConnector):
            raise RuntimeError("the worker's job queue must use the psycopg connector")
        return OutboxDispatcher(
            connector.pool,
            ProcrastinateJobDeferrer(self.job_app),
            events=self._events,
            subscribers=self._subscribers,
            jobs=self._jobs,
            batch_size=self._options.batch_size,
        )

    async def run(self) -> None:
        # A heartbeat left by an earlier run says nothing about this one.
        if self._options.heartbeat_path is not None:
            self._options.heartbeat_path.unlink(missing_ok=True)
        self._job_worker = asyncio.create_task(self._run_jobs(), name="procrastinate-worker")
        loops = [
            self._job_worker,
            asyncio.create_task(self._dispatch_forever(), name="outbox-dispatcher"),
            asyncio.create_task(self._recover_stalled_forever(), name="stalled-job-recovery"),
        ]
        try:
            done, _ = await asyncio.wait(loops, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for loop in loops:
                loop.cancel()
            await asyncio.gather(*loops, return_exceptions=True)
            self._job_worker = None
        for finished in done:
            if not finished.cancelled() and (error := finished.exception()) is not None:
                raise error

    async def _run_jobs(self) -> None:
        await self.job_app.run_worker_async(
            concurrency=self._options.concurrency,
            fetch_job_polling_interval=self._options.fetch_job_polling_interval,
            install_signal_handlers=self._options.install_signal_handlers,
            delete_jobs="successful",
            stalled_worker_timeout=STALLED_WORKER_SECONDS,
        )

    async def _dispatch_forever(self) -> None:
        dispatcher = self.dispatcher
        while True:
            try:
                dispatched = await dispatcher.dispatch_batch()
            except Exception:
                # A failed batch is rolled back as a whole and claimed again on the next poll.
                logger.exception("outbox_dispatch_failed dependency=postgresql")
                dispatched = 0
            else:
                self._beat()
            # A batch holds one row per aggregate, so the next row of an aggregate is claimed
            # by the next batch: keep going while there is work.
            if dispatched == 0:
                await asyncio.sleep(self._options.poll_interval_seconds)

    async def _recover_stalled_forever(self) -> None:
        while True:
            await asyncio.sleep(self._options.stalled_check_interval_seconds)
            try:
                await retry_stalled_jobs(self.job_app)
            except Exception:
                logger.exception("stalled_job_recovery_failed dependency=postgresql")

    def _beat(self) -> None:
        """Refresh the heartbeat after a dispatcher poll, while the job worker is running too.

        The health check therefore fails when the dispatcher cannot reach the database, when
        either loop has stopped, and after a restart until the first poll.
        """
        job_worker = self._job_worker
        if (
            self._options.heartbeat_path is not None
            and job_worker is not None
            and not job_worker.done()
        ):
            self._options.heartbeat_path.touch()


def build_runtime(settings: Settings, options: WorkerOptions | None = None) -> WorkerRuntime:
    """Compose the worker. Registry defects raise here, before any connection opens."""
    events = build_event_registry()
    # Fails the start while a module that must contribute to the data export has no provider.
    build_export_providers()
    return WorkerRuntime(
        database_url=settings.database_url,
        database_url_async=settings.database_url_async,
        connect_timeout=settings.database_connect_timeout,
        events=events,
        subscribers=build_subscriber_registry(events),
        jobs=build_job_registry(),
        options=WorkerOptions.from_settings(settings) if options is None else options,
    )


async def _run_worker(settings: Settings) -> None:
    async with build_runtime(settings) as runtime:
        logger.info("worker_started jobs=%s", ",".join(build_job_registry().names))
        await runtime.run()
    logger.info("worker_stopped")


async def _run_job(settings: Settings, job_name: str) -> int:
    runtime = build_runtime(settings)
    async with runtime:
        try:
            job_id = await defer_job_now(runtime.job_app, build_job_registry(), job_name)
        except UnknownJobError as error:
            print(error, file=sys.stderr)
            return 2
    print(f"Job {job_name} queued with id {job_id}; the worker runs it.")
    return 0


def heartbeat_is_fresh(
    path: Path | None = None,
    *,
    max_age_seconds: float = HEARTBEAT_MAX_AGE_SECONDS,
    now: float | None = None,
) -> bool:
    """True when the dispatcher completed a poll against the database recently."""
    try:
        beat_at = (HEARTBEAT_PATH if path is None else path).stat().st_mtime
    except OSError:
        return False
    return (time.time() if now is None else now) - beat_at <= max_age_seconds


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.worker")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("run", help="run the dispatcher and the job worker (default)")
    run_job = commands.add_parser("run-job", help="queue one run of a job for the worker")
    run_job.add_argument("name", help="job name, <module>.<job>")
    commands.add_parser("health", help="exit 0 when the worker's dispatcher is alive")
    arguments = parser.parse_args(argv)

    if arguments.command == "health":
        return 0 if heartbeat_is_fresh() else 1

    settings = get_settings()
    configure_logging(settings.log_level)
    if arguments.command == "run-job":
        return asyncio.run(_run_job(settings, arguments.name))
    with suppress(KeyboardInterrupt):
        asyncio.run(_run_worker(settings))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
