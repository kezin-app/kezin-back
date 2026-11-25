from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.outbox.models import OutboxDeadLetterModel


def describe_error(error: BaseException) -> str:
    """The stored reason of a dead letter: the error type, never its text or arguments."""
    error_type = type(error)
    return f"{error_type.__module__}.{error_type.__qualname__}"


async def write_dead_letter(
    session_maker: async_sessionmaker[AsyncSession],
    *,
    subscriber: str,
    outbox_id: UUID,
    name: str,
    attempts: int,
    last_error: str,
) -> None:
    """Record a dead letter in its own transaction. One row per (subscriber, outbox row)."""
    async with session_maker() as session:
        await session.execute(
            insert(OutboxDeadLetterModel)
            .values(
                subscriber=subscriber,
                outbox_id=outbox_id,
                name=name,
                attempts=attempts,
                last_error=last_error,
                dead_at=datetime.now(UTC),
            )
            .on_conflict_do_nothing(
                index_elements=[
                    OutboxDeadLetterModel.subscriber,
                    OutboxDeadLetterModel.outbox_id,
                ]
            )
        )
        await session.commit()
