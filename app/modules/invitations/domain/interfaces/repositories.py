from collections.abc import Collection
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.invitations.domain.entities import PrivateLink
from app.modules.invitations.domain.enums import ExpiredReason, PrivateLinkStatus


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...


class PrivateLinkRepository(Protocol):
    async def get(self, link_id: UUID, *, for_update: bool = False) -> PrivateLink | None: ...

    async def record_redemption(
        self, *, link_id: UUID, user_id: UUID, event_id: UUID, now: datetime
    ) -> None:
        """One redemption per user and link; a second one changes nothing."""
        ...

    async def get_active_by_event(
        self, event_id: UUID, *, for_update: bool = False
    ) -> PrivateLink | None:
        """The event's active link; `for_update` locks the row (the partial unique index is the
        last guard against two active links)."""
        ...

    async def create(
        self,
        *,
        event_id: UUID,
        created_by: UUID,
        expires_at: datetime | None,
        max_uses: int | None,
        now: datetime,
    ) -> PrivateLink:
        """Inserts an active link; raises `PrivateLinkAlreadyActiveError` when one exists."""
        ...

    async def update_limits(
        self, link_id: UUID, *, expires_at: datetime | None, max_uses: int | None
    ) -> PrivateLink: ...

    async def end(
        self,
        link_id: UUID,
        *,
        status: PrivateLinkStatus,
        ended_at: datetime,
        expired_reason: ExpiredReason | None = None,
        replaced_by_id: UUID | None = None,
    ) -> None: ...


class InvitationRepository(Protocol):
    async def list_invited_recipient_ids(
        self, *, event_id: UUID, sender_id: UUID, recipient_ids: Collection[UUID]
    ) -> frozenset[UUID]:
        """Of `recipient_ids`, those the sender already invited to the event."""
        ...
