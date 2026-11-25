import logging
from collections.abc import Mapping
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.common.events.registry import EventRegistry, JobRegistry, SubscriberRegistry
from app.core.outbox.dead_letters import describe_error
from app.core.outbox.plan import DeadLetter, DeferJob, DeliverEvent, OutboxRow, decide

logger = logging.getLogger(__name__)

DISPATCHER_SUBSCRIBER = "platform.dispatcher"

# Only the first undispatched row of an aggregate is claimed. Jobs of one (subscriber,
# aggregate) run in the order they were deferred, so a later row is deferred only after the
# earlier one is committed as dispatched, whoever dispatches it. Every claimed row can
# therefore be dispatched: a batch never consists of rows that must wait.
_CLAIM = """
    SELECT candidate.outbox_id, candidate.name, candidate.version, candidate.aggregate_type,
           candidate.aggregate_id, candidate.aggregate_seq, candidate.payload,
           candidate.schedule_at, candidate.queueing_lock
    FROM outbox_events AS candidate
    WHERE candidate.dispatched_at IS NULL
      AND NOT EXISTS (
          SELECT 1
          FROM outbox_events AS earlier
          WHERE earlier.dispatched_at IS NULL
            AND earlier.aggregate_type = candidate.aggregate_type
            AND earlier.aggregate_id = candidate.aggregate_id
            AND earlier.aggregate_seq < candidate.aggregate_seq
      )
    ORDER BY candidate.occurred_at, candidate.aggregate_seq
    LIMIT %(limit)s
    FOR UPDATE OF candidate SKIP LOCKED
"""
_MARK_DISPATCHED = """
    UPDATE outbox_events SET dispatched_at = now() WHERE outbox_id = ANY(%(dispatched)s)
"""
_DEAD_LETTER = """
    INSERT INTO outbox_dead_letters (subscriber, outbox_id, name, attempts, last_error, dead_at)
    VALUES (%(subscriber)s, %(outbox_id)s, %(name)s, 0, %(last_error)s, now())
    ON CONFLICT (subscriber, outbox_id) DO NOTHING
"""


class JobAlreadyQueuedError(Exception):
    """A job with the same queueing lock is already waiting in the queue."""


class JobDeferrer(Protocol):
    """Defers jobs on the dispatcher's connection, so they commit with the outbox rows.

    Both methods raise `JobAlreadyQueuedError` when the queueing lock is taken.
    """

    async def defer_delivery(
        self,
        connection: AsyncConnection[Any],
        *,
        subscriber: str,
        outbox_id: UUID,
        event_name: str,
        aggregate_id: UUID,
    ) -> None: ...

    async def defer_job(
        self,
        connection: AsyncConnection[Any],
        *,
        job_name: str,
        outbox_id: UUID,
        args: Mapping[str, Any],
        schedule_at: datetime | None,
        queueing_lock: str | None,
    ) -> None: ...


class OutboxDispatcher:
    """Moves committed outbox rows into the job queue.

    One batch is one database transaction: claim rows (`FOR UPDATE SKIP LOCKED`), defer their
    jobs, mark them dispatched, commit. A crash before the commit undoes all three, and the
    rows are claimed again.
    """

    def __init__(
        self,
        pool: AsyncConnectionPool[Any],
        deferrer: JobDeferrer,
        *,
        events: EventRegistry,
        subscribers: SubscriberRegistry,
        jobs: JobRegistry,
        batch_size: int,
    ) -> None:
        self._pool = pool
        self._deferrer = deferrer
        self._events = events
        self._subscribers = subscribers
        self._jobs = jobs
        self._batch_size = batch_size

    @property
    def batch_size(self) -> int:
        return self._batch_size

    async def dispatch_batch(self) -> int:
        """Dispatch up to one batch. Returns the number of rows marked dispatched."""
        async with self._pool.connection() as connection, connection.transaction():
            rows = await self._claim(connection)
            if not rows:
                return 0
            for row in rows:
                await self._dispatch_isolated(connection, row)
            await connection.execute(
                _MARK_DISPATCHED,
                {"dispatched": [row.outbox_id for row in rows]},
            )
            return len(rows)

    async def _claim(self, connection: AsyncConnection[Any]) -> list[OutboxRow]:
        async with connection.cursor(row_factory=dict_row) as cursor:
            await cursor.execute(_CLAIM, {"limit": self._batch_size})
            return [OutboxRow(**record) for record in await cursor.fetchall()]

    async def _dispatch_isolated(self, connection: AsyncConnection[Any], row: OutboxRow) -> None:
        """Dispatch one row in a savepoint, so a row that cannot be deferred stops only itself.

        Its deferrals are undone and the row is dead-lettered. If the connection itself is
        broken the dead letter fails too, the batch rolls back and is claimed again.
        """
        try:
            async with connection.transaction():
                await self._dispatch(connection, row)
        except Exception as error:
            await self._dead_letter(connection, row, describe_error(error), error)

    async def _dispatch(self, connection: AsyncConnection[Any], row: OutboxRow) -> None:
        decision = decide(row, self._events, self._subscribers, self._jobs)
        if isinstance(decision, DeadLetter):
            await self._dead_letter(connection, row, decision.reason)
        elif isinstance(decision, DeferJob):
            await self._defer_job(connection, row, decision.job_name)
        elif isinstance(decision, DeliverEvent):
            for subscriber in decision.subscribers:
                await self._defer_delivery(connection, row, subscriber)

    async def _defer_delivery(
        self,
        connection: AsyncConnection[Any],
        row: OutboxRow,
        subscriber: str,
    ) -> None:
        try:
            # A refused deferral aborts only this savepoint, not the batch.
            async with connection.transaction():
                await self._deferrer.defer_delivery(
                    connection,
                    subscriber=subscriber,
                    outbox_id=row.outbox_id,
                    event_name=row.name,
                    aggregate_id=row.aggregate_id,
                )
        except JobAlreadyQueuedError:
            logger.info(
                "outbox_delivery_already_queued outbox_id=%s subscriber=%s name=%s",
                row.outbox_id,
                subscriber,
                row.name,
            )

    async def _defer_job(
        self,
        connection: AsyncConnection[Any],
        row: OutboxRow,
        job_name: str,
    ) -> None:
        try:
            async with connection.transaction():
                await self._deferrer.defer_job(
                    connection,
                    job_name=job_name,
                    outbox_id=row.outbox_id,
                    args=row.payload,
                    schedule_at=row.schedule_at,
                    queueing_lock=row.queueing_lock,
                )
        except JobAlreadyQueuedError:
            logger.info(
                "outbox_job_request_dropped outbox_id=%s job=%s queueing_lock=%s "
                "cause=already_queued",
                row.outbox_id,
                job_name,
                row.queueing_lock,
            )

    async def _dead_letter(
        self,
        connection: AsyncConnection[Any],
        row: OutboxRow,
        reason: str,
        error: BaseException | None = None,
    ) -> None:
        logger.error(
            "outbox_row_dead_lettered outbox_id=%s subscriber=%s name=%s cause=%s",
            row.outbox_id,
            DISPATCHER_SUBSCRIBER,
            row.name,
            reason,
            exc_info=error,
        )
        await connection.execute(
            _DEAD_LETTER,
            {
                "subscriber": DISPATCHER_SUBSCRIBER,
                "outbox_id": row.outbox_id,
                "name": row.name,
                "last_error": reason,
            },
        )
