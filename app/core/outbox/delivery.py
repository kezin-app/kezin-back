import logging
from enum import StrEnum
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.events.envelope import EventEnvelope
from app.common.events.registry import SubscriberRegistry
from app.core.database import SqlAlchemyUnitOfWork
from app.core.outbox.dead_letters import describe_error, write_dead_letter
from app.core.outbox.inbox import SqlAlchemyEventInbox
from app.core.outbox.models import EventInboxModel, OutboxEventModel

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 10
RETRY_BASE_SECONDS = 2.0
RETRY_MAX_SECONDS = 300.0
ATTEMPT_LIMIT_REASON = "attempt limit reached before a delivery completed"
_MAX_BACKOFF_EXPONENT = 30


class DeliveryOutcome(StrEnum):
    DELIVERED = "delivered"
    DUPLICATE = "duplicate"
    DEAD_LETTERED = "dead_lettered"


class PermanentDeliveryError(LookupError):
    """A delivery that no retry can fix. It is dead-lettered at once."""


class OutboxEventNotFoundError(PermanentDeliveryError):
    def __init__(self, outbox_id: UUID) -> None:
        super().__init__(f"outbox event {outbox_id} does not exist")


class SubscriberNotRegisteredError(PermanentDeliveryError):
    def __init__(self, subscriber: str) -> None:
        super().__init__(f"subscriber {subscriber} is not registered")


def retry_delay_seconds(
    previous_attempts: int,
    *,
    base_seconds: float = RETRY_BASE_SECONDS,
    max_seconds: float = RETRY_MAX_SECONDS,
) -> float:
    """Exponential backoff before the next attempt: base, 2·base, 4·base, … up to the cap."""
    exponent = min(max(previous_attempts, 0), _MAX_BACKOFF_EXPONENT)
    return float(min(base_seconds * 2**exponent, max_seconds))


def is_last_attempt(previous_attempts: int, max_attempts: int = MAX_ATTEMPTS) -> bool:
    return previous_attempts + 1 >= max_attempts


class EventDelivery:
    """Runs one subscriber for one event and applies the retry and dead-letter policy.

    The inbox row and the effect commit together, through the unit of work: the after-commit
    callbacks the subscriber registered on its session run once the commit succeeded
    (`app/common/after_commit.py`), and a failed effect or commit drops them. A failed attempt re-raises so the job queue
    retries it with backoff; the attempt number `max_attempts` writes a dead letter instead and
    ends the job, which frees the aggregate's lock for later events. An error no retry can fix
    is dead-lettered on the first attempt.
    """

    def __init__(
        self,
        session_maker: async_sessionmaker[AsyncSession],
        subscribers: SubscriberRegistry,
        *,
        max_attempts: int = MAX_ATTEMPTS,
    ) -> None:
        self._session_maker = session_maker
        self._subscribers = subscribers
        self._max_attempts = max_attempts

    async def deliver(
        self,
        *,
        subscriber: str,
        outbox_id: UUID,
        event_name: str,
        previous_attempts: int,
    ) -> DeliveryOutcome:
        if previous_attempts >= self._max_attempts:
            return await self._close_exhausted(
                subscriber=subscriber,
                outbox_id=outbox_id,
                event_name=event_name,
                previous_attempts=previous_attempts,
            )
        try:
            handled = await self._run(subscriber, outbox_id)
        except Exception as error:
            permanent = isinstance(error, PermanentDeliveryError)
            if not permanent and not is_last_attempt(previous_attempts, self._max_attempts):
                raise
            await self._dead_letter(
                subscriber=subscriber,
                outbox_id=outbox_id,
                event_name=event_name,
                attempts=previous_attempts + 1,
                last_error=describe_error(error),
                error=error,
            )
            return DeliveryOutcome.DEAD_LETTERED
        return DeliveryOutcome.DELIVERED if handled else DeliveryOutcome.DUPLICATE

    async def _close_exhausted(
        self,
        *,
        subscriber: str,
        outbox_id: UUID,
        event_name: str,
        previous_attempts: int,
    ) -> DeliveryOutcome:
        """End a job that is past its attempt limit without running the effect again.

        The job got here because its last attempt did not finish: the worker died in it, or the
        dead letter could not be written. If the effect is committed there is nothing to
        record; otherwise the dead letter is still owed.
        """
        async with self._session_maker() as session:
            delivered = await session.scalar(
                select(EventInboxModel.outbox_id).where(
                    EventInboxModel.subscriber == subscriber,
                    EventInboxModel.outbox_id == outbox_id,
                )
            )
        if delivered is not None:
            return DeliveryOutcome.DUPLICATE
        await self._dead_letter(
            subscriber=subscriber,
            outbox_id=outbox_id,
            event_name=event_name,
            attempts=previous_attempts,
            last_error=ATTEMPT_LIMIT_REASON,
            error=None,
        )
        return DeliveryOutcome.DEAD_LETTERED

    async def _run(self, subscriber_name: str, outbox_id: UUID) -> bool:
        subscriber = self._subscribers.get(subscriber_name)
        if subscriber is None:
            raise SubscriberNotRegisteredError(subscriber_name)
        async with self._session_maker() as session:
            event = await self._read_event(session, outbox_id)
            handled = await subscriber.deliver(event, session, SqlAlchemyEventInbox(session))
            await SqlAlchemyUnitOfWork(session).commit()
        return handled

    async def _read_event(self, session: AsyncSession, outbox_id: UUID) -> EventEnvelope:
        row = await session.scalar(
            select(OutboxEventModel).where(OutboxEventModel.outbox_id == outbox_id)
        )
        if row is None:
            raise OutboxEventNotFoundError(outbox_id)
        return EventEnvelope(
            outbox_id=row.outbox_id,
            name=row.name,
            version=row.version,
            occurred_at=row.occurred_at,
            aggregate_type=row.aggregate_type,
            aggregate_id=row.aggregate_id,
            aggregate_seq=row.aggregate_seq,
            payload=row.payload,
        )

    async def _dead_letter(
        self,
        *,
        subscriber: str,
        outbox_id: UUID,
        event_name: str,
        attempts: int,
        last_error: str,
        error: BaseException | None,
    ) -> None:
        await write_dead_letter(
            self._session_maker,
            subscriber=subscriber,
            outbox_id=outbox_id,
            name=event_name,
            attempts=attempts,
            last_error=last_error,
        )
        # Logged once the dead letter is durable: a failed write is retried and logs then.
        logger.error(
            "outbox_delivery_dead_lettered outbox_id=%s subscriber=%s name=%s attempts=%s cause=%s",
            outbox_id,
            subscriber,
            event_name,
            attempts,
            last_error,
            exc_info=error,
        )
