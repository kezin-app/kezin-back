from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.outbox.models import EventInboxModel


class SqlAlchemyEventInbox:
    """`event_inbox` on the session of the subscriber's effect."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record(self, subscriber: str, outbox_id: UUID) -> bool:
        inserted = await self._session.scalar(
            insert(EventInboxModel)
            .values(subscriber=subscriber, outbox_id=outbox_id)
            .on_conflict_do_nothing(
                index_elements=[EventInboxModel.subscriber, EventInboxModel.outbox_id]
            )
            .returning(EventInboxModel.outbox_id)
        )
        return inserted is not None
