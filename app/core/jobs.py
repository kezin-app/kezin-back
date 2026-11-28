"""procrastinate wiring of the worker process (AD-5). The API never imports this module."""

import logging
import time
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from procrastinate import App, JobContext, PsycopgConnector, RetryDecision
from procrastinate.exceptions import AlreadyEnqueued
from procrastinate.jobs import Job, LockMode
from procrastinate.retry import BaseRetryStrategy
from psycopg import AsyncConnection
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.events.jobs import JobDefinition, job_request_name
from app.common.events.registry import JobRegistry
from app.core.database import SqlAlchemyUnitOfWork
from app.core.outbox.dead_letters import describe_error, write_dead_letter
from app.core.outbox.delivery import (
    MAX_ATTEMPTS,
    RETRY_BASE_SECONDS,
    RETRY_MAX_SECONDS,
    EventDelivery,
    is_last_attempt,
    retry_delay_seconds,
)
from app.core.outbox.dispatcher import JobAlreadyQueuedError

logger = logging.getLogger(__name__)

DELIVERY_TASK_NAME = "platform.deliver_event"
OUTBOX_QUEUE = "outbox"
JOBS_QUEUE = "jobs"
STALLED_WORKER_SECONDS = 30.0


def build_job_app(database_url: str, *, max_connections: int) -> App:
    """The procrastinate application on psycopg 3. Open it before deferring or running."""
    return App(
        connector=PsycopgConnector(
            conninfo=database_url,
            min_size=1,
            max_size=max_connections,
            kwargs={"application_name": "kezin-worker"},
        )
    )


class BackoffRetryStrategy(BaseRetryStrategy):
    """Exponential backoff for deliveries and jobs.

    `max_attempts` None never gives up here: a delivery ends its own retries by returning
    normally once its dead letter is written. With a limit, the failure of the last attempt is
    final and the job is closed as failed.
    """

    def __init__(
        self,
        *,
        base_seconds: float = RETRY_BASE_SECONDS,
        max_seconds: float = RETRY_MAX_SECONDS,
        max_attempts: int | None = None,
    ) -> None:
        self._base_seconds = base_seconds
        self._max_seconds = max_seconds
        self._max_attempts = max_attempts

    def get_retry_decision(self, *, exception: BaseException, job: Job) -> RetryDecision | None:
        if self._max_attempts is not None and is_last_attempt(job.attempts, self._max_attempts):
            return None
        delay = retry_delay_seconds(
            job.attempts,
            base_seconds=self._base_seconds,
            max_seconds=self._max_seconds,
        )
        return RetryDecision(retry_at=datetime.now(UTC) + timedelta(seconds=delay))


def delivery_queueing_lock(subscriber: str, outbox_id: UUID) -> str:
    return f"{subscriber}:{outbox_id}"


def delivery_lock(subscriber: str, aggregate_id: UUID) -> str:
    return f"{subscriber}:{aggregate_id}"


def register_delivery_task(
    job_app: App,
    delivery: EventDelivery,
    retry: BackoffRetryStrategy,
) -> None:
    @job_app.task(name=DELIVERY_TASK_NAME, queue=OUTBOX_QUEUE, pass_context=True, retry=retry)
    async def deliver_event(
        context: JobContext,
        *,
        subscriber: str,
        outbox_id: str,
        event_name: str,
    ) -> None:
        outcome = await delivery.deliver(
            subscriber=subscriber,
            outbox_id=UUID(outbox_id),
            event_name=event_name,
            previous_attempts=context.job.attempts,
        )
        logger.info(
            "outbox_delivery_finished outbox_id=%s subscriber=%s name=%s outcome=%s attempt=%s",
            outbox_id,
            subscriber,
            event_name,
            outcome.value,
            context.job.attempts + 1,
        )


class JobRunner:
    """Runs a job handler in one transaction and commits it through the unit of work, so the
    after-commit callbacks the handler registered on its session run once the commit succeeded
    (`app/common/after_commit.py`); a failed handler or commit drops them.

    A failed run is retried with backoff. When the last attempt fails, the job is logged at
    ERROR by name and, if an outbox job request asked for it, recorded in `outbox_dead_letters`
    with the job name as the subscriber.
    """

    def __init__(
        self,
        session_maker: async_sessionmaker[AsyncSession],
        *,
        max_attempts: int = MAX_ATTEMPTS,
    ) -> None:
        self._session_maker = session_maker
        self._max_attempts = max_attempts

    async def run(
        self,
        definition: JobDefinition,
        args: Mapping[str, Any],
        *,
        outbox_id: UUID | None,
        previous_attempts: int,
    ) -> None:
        started = time.monotonic()
        try:
            async with self._session_maker() as session:
                await definition.handler(session, args)
                await SqlAlchemyUnitOfWork(session).commit()
        except Exception as error:
            if is_last_attempt(previous_attempts, self._max_attempts):
                await self._give_up(definition.name, outbox_id, previous_attempts + 1, error)
            raise
        logger.info(
            "job_succeeded job=%s duration_ms=%s",
            definition.name,
            round((time.monotonic() - started) * 1000),
        )

    async def _give_up(
        self,
        job_name: str,
        outbox_id: UUID | None,
        attempts: int,
        error: Exception,
    ) -> None:
        if outbox_id is not None:
            try:
                await write_dead_letter(
                    self._session_maker,
                    subscriber=job_name,
                    outbox_id=outbox_id,
                    name=job_request_name(job_name),
                    attempts=attempts,
                    last_error=describe_error(error),
                )
            except Exception:
                logger.exception(
                    "job_dead_letter_write_failed job=%s outbox_id=%s dependency=postgresql",
                    job_name,
                    outbox_id,
                )
        logger.error(
            "job_failed_permanently job=%s outbox_id=%s attempts=%s cause=%s",
            job_name,
            outbox_id,
            attempts,
            describe_error(error),
            exc_info=error,
        )


def register_jobs(
    job_app: App,
    jobs: JobRegistry,
    runner: JobRunner,
    retry: BackoffRetryStrategy,
) -> None:
    """Register every declared job as a task; a job with `cron` is also deferred on schedule."""
    for name in jobs.names:
        _register_job(job_app, jobs.by_name[name], runner, retry)


def _register_job(
    job_app: App,
    definition: JobDefinition,
    runner: JobRunner,
    retry: BackoffRetryStrategy,
) -> None:
    async def run_job(
        context: JobContext,
        timestamp: int | None = None,
        outbox_id: str | None = None,
        **args: Any,
    ) -> None:
        # `timestamp` is the tick of a scheduled run and `outbox_id` the job request a run came
        # from; neither is part of the job's own args, except the tick a periodic job may read.
        await runner.run(
            definition,
            args if timestamp is None else {**args, "timestamp": timestamp},
            outbox_id=None if outbox_id is None else UUID(outbox_id),
            previous_attempts=context.job.attempts,
        )

    task = job_app.task(
        name=definition.name,
        queue=JOBS_QUEUE,
        pass_context=True,
        retry=retry,
    )(run_job)
    if definition.cron is not None:
        # The queueing lock keeps one waiting run per periodic job.
        job_app.periodic(cron=definition.cron, queueing_lock=definition.name)(task)


class ProcrastinateJobDeferrer:
    """Defers on the caller's psycopg connection, inside the caller's transaction."""

    def __init__(self, job_app: App) -> None:
        self._job_app = job_app

    async def defer_delivery(
        self,
        connection: AsyncConnection[Any],
        *,
        subscriber: str,
        outbox_id: UUID,
        event_name: str,
        aggregate_id: UUID,
    ) -> None:
        deferrer = self._job_app.tasks[DELIVERY_TASK_NAME].configure(
            queueing_lock=delivery_queueing_lock(subscriber, outbox_id),
            lock=delivery_lock(subscriber, aggregate_id),
            lock_mode=LockMode.ORDERED,
            connection=connection,
        )
        try:
            await deferrer.defer_async(
                subscriber=subscriber,
                outbox_id=str(outbox_id),
                event_name=event_name,
            )
        except AlreadyEnqueued as error:
            raise JobAlreadyQueuedError from error

    async def defer_job(
        self,
        connection: AsyncConnection[Any],
        *,
        job_name: str,
        outbox_id: UUID,
        args: Mapping[str, Any],
        schedule_at: datetime | None,
        queueing_lock: str | None,
    ) -> None:
        deferrer = self._job_app.tasks[job_name].configure(
            queueing_lock=queueing_lock,
            schedule_at=schedule_at,
            connection=connection,
        )
        try:
            await deferrer.defer_async(**args, outbox_id=str(outbox_id))
        except AlreadyEnqueued as error:
            raise JobAlreadyQueuedError from error


async def defer_job_now(job_app: App, jobs: JobRegistry, job_name: str) -> int:
    """Queue one run of a declared job outside its schedule. Returns the queue's job id."""
    if jobs.get(job_name) is None:
        known = ", ".join(jobs.names) or "none"
        raise UnknownJobError(f"Unknown job {job_name!r}. Known jobs: {known}.")
    return await job_app.tasks[job_name].defer_async()


class UnknownJobError(LookupError):
    pass


async def retry_stalled_jobs(job_app: App) -> int:
    """Put jobs of a dead worker back in the queue, so their lock is released.

    Without this a worker that dies in the middle of a delivery would leave its job `doing`
    forever and block every later event of that (subscriber, aggregate).
    """
    stalled = list(
        await job_app.job_manager.get_stalled_jobs(seconds_since_heartbeat=STALLED_WORKER_SECONDS)
    )
    retried = 0
    for job in stalled:
        try:
            await job_app.job_manager.retry_job(job)
        except Exception:
            # One job that cannot be put back must not keep the others stuck.
            logger.warning(
                "stalled_job_retry_failed task=%s job_id=%s dependency=postgresql",
                job.task_name,
                job.id,
                exc_info=True,
            )
            continue
        retried += 1
        logger.warning("job_retried_after_worker_stall task=%s job_id=%s", job.task_name, job.id)
    return retried
