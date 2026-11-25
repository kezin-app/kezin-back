import re
from abc import ABC, abstractmethod
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.envelope import EventEnvelope

SUBSCRIBER_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")


class EventInbox(Protocol):
    """The per-subscriber record of handled events, bound to the effect's transaction."""

    async def record(self, subscriber: str, outbox_id: UUID) -> bool:
        """Insert the inbox row. False means the row exists: the effect is already committed."""
        ...


class Subscriber(ABC):
    """A reaction of one module to one event.

    `name` is stable (`<module>.<reaction>`): it is the inbox key and part of the delivery
    locks, so renaming it re-delivers past events. Delivery is at-least-once; `deliver` writes
    the inbox row in the transaction of the effect, so a repeated delivery has no effect.
    """

    name: str
    event_name: str
    event_version: int = 1

    async def deliver(
        self,
        event: EventEnvelope,
        session: AsyncSession,
        inbox: EventInbox,
    ) -> bool:
        """Run the effect once. Returns False when this event was handled before.

        The caller owns the transaction: it commits the inbox row and the effect together, or
        rolls both back.
        """
        if not await inbox.record(self.name, event.outbox_id):
            return False
        await self.handle(event, session)
        return True

    @abstractmethod
    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        """Apply the effect on `session` without committing."""
