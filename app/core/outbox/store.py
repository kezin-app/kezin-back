from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.envelope import DomainEvent, EventEnvelope
from app.common.events.jobs import (
    JOB_NAME_PATTERN,
    RESERVED_JOB_ARG_KEYS,
    JobRequest,
    job_request_name,
)
from app.common.events.json_safe import to_json_safe
from app.common.events.outbox import InvalidJobRequestError, UnregisteredEventError
from app.common.events.registry import EventRegistry
from app.core.outbox.models import OutboxEventModel

JOB_REQUEST_AGGREGATE_TYPE = "job_request"
JOB_REQUEST_VERSION = 1

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


def aggregate_lock_key(aggregate_type: str, aggregate_id: UUID) -> str:
    return f"outbox:{aggregate_type}:{aggregate_id}"


class OutboxStore:
    """Appends events and job requests to `outbox_events` on the caller's session.

    It never commits and never reaches the job queue: a row is dispatched only after the
    caller's transaction commits, and a rollback leaves nothing behind.
    """

    def __init__(
        self,
        session: AsyncSession,
        events: EventRegistry,
        clock: Clock = utc_now,
    ) -> None:
        self._session = session
        self._events = events
        self._clock = clock

    async def emit(self, event: DomainEvent) -> EventEnvelope:
        if not self._events.has(event.name, event.version):
            raise UnregisteredEventError(event.name, event.version)
        payload = to_json_safe(event.payload, f"payload of {event.name}")
        # The sequence is taken first: `occurred_at` is then read under the aggregate's lock,
        # so within one aggregate a later sequence never has an earlier time.
        aggregate_seq = await self._next_aggregate_seq(event.aggregate_type, event.aggregate_id)
        envelope = EventEnvelope(
            outbox_id=uuid4(),
            name=event.name,
            version=event.version,
            occurred_at=self._clock(),
            aggregate_type=event.aggregate_type,
            aggregate_id=event.aggregate_id,
            aggregate_seq=aggregate_seq,
            payload=payload,
        )
        await self._session.execute(
            insert(OutboxEventModel).values(
                outbox_id=envelope.outbox_id,
                name=envelope.name,
                version=envelope.version,
                occurred_at=envelope.occurred_at,
                aggregate_type=envelope.aggregate_type,
                aggregate_id=envelope.aggregate_id,
                aggregate_seq=envelope.aggregate_seq,
                payload=envelope.payload,
            )
        )
        return envelope

    async def request_job(self, request: JobRequest) -> UUID:
        if JOB_NAME_PATTERN.fullmatch(request.job_name) is None:
            raise InvalidJobRequestError(f"job {request.job_name!r} is not named <module>.<job>")
        if request.schedule_at is not None and request.schedule_at.utcoffset() is None:
            raise InvalidJobRequestError(
                f"job request {request.job_name} has a schedule_at without a time zone"
            )
        if request.queueing_lock is not None and not request.queueing_lock:
            raise InvalidJobRequestError(
                f"job request {request.job_name} has an empty queueing_lock"
            )
        for key in request.args:
            if not isinstance(key, str) or not key.isidentifier():
                raise InvalidJobRequestError(
                    f"job request {request.job_name} has the args key {key!r}, "
                    "which is not an identifier"
                )
            if key in RESERVED_JOB_ARG_KEYS:
                raise InvalidJobRequestError(
                    f"job request {request.job_name} uses the reserved args key {key!r}"
                )
        args = to_json_safe(request.args, f"args of {request.job_name}")
        outbox_id = uuid4()
        await self._session.execute(
            insert(OutboxEventModel).values(
                outbox_id=outbox_id,
                name=job_request_name(request.job_name),
                version=JOB_REQUEST_VERSION,
                occurred_at=self._clock(),
                aggregate_type=JOB_REQUEST_AGGREGATE_TYPE,
                aggregate_id=outbox_id,
                aggregate_seq=1,
                payload=args,
                schedule_at=request.schedule_at,
                queueing_lock=request.queueing_lock,
            )
        )
        return outbox_id

    async def _next_aggregate_seq(self, aggregate_type: str, aggregate_id: UUID) -> int:
        """Assign the next sequence number of the aggregate.

        The transaction-level advisory lock makes concurrent emitters of one aggregate take
        their numbers one after another, so a number becomes visible only after every lower
        one is committed. The unique constraint still refuses a duplicate.
        """
        await self._session.execute(
            select(
                func.pg_advisory_xact_lock(
                    func.hashtextextended(aggregate_lock_key(aggregate_type, aggregate_id), 0)
                )
            )
        )
        last_seq = await self._session.scalar(
            select(func.max(OutboxEventModel.aggregate_seq)).where(
                OutboxEventModel.aggregate_type == aggregate_type,
                OutboxEventModel.aggregate_id == aggregate_id,
            )
        )
        return (last_seq or 0) + 1
