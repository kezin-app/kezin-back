from datetime import datetime
from uuid import UUID

from app.modules.invitations.domain.enums import ExpiredReason, PrivateLinkStatus
from app.modules.invitations.domain.interfaces.repositories import PrivateLinkRepository


class ExpireLinkOnCancelUseCase:
    """`events.event.cancelled` → the active link becomes `expired` with `event_cancelled`, so
    preview and redeem answer the cancelled variant (BRQ-12 A11; D-I3). A second delivery finds
    no active link."""

    def __init__(self, links: PrivateLinkRepository) -> None:
        self._links = links

    async def execute(self, event_id: UUID, cancelled_at: datetime) -> bool:
        link = await self._links.get_active_by_event(event_id, for_update=True)
        if link is None:
            return False
        await self._links.end(
            link.id,
            status=PrivateLinkStatus.EXPIRED,
            ended_at=cancelled_at,
            expired_reason=ExpiredReason.EVENT_CANCELLED,
        )
        return True
