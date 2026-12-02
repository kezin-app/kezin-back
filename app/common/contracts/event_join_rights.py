"""Event join right port. Owner: invitations. Consumers: participations, events.

Events uses it for the audience `restricted` on a Private Event page: any holder of a valid join
right, besides pending and waitlisted users (BRQ-07 S3.3, S4.2, S5.2, AC11-AC13; BRQ-12 A10).
Until the invitations epic, events binds it to an `INTERIM (epic 14)` adapter. The invitations
epic adds `PrivateLinkUseService` to this file.
"""

from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class JoinRight:
    granted: bool
    via: Literal["invitation", "private_link"] | None


class EventJoinRightReader(Protocol):
    async def get_join_right(self, event_id: UUID, user_id: UUID) -> JoinRight: ...

    # granted = an active in-app invitation to the user, or a still-active private link the user
    # redeemed


class PrivateLinkInvalid(Exception):
    """PRIVATE_LINK_INVALID (410): the link is revoked, replaced, expired or out of uses."""


class PrivateLinkUseService(Protocol):
    """Owner: invitations. Consumer: participations.

    A writing port (AD-3): it runs on the caller's session and never commits. Participations
    calls it in the transaction that accepts a Join relying on a redeemed private link, after its
    counter lock. Lock order: participations' event counter row, then the `private_links` row
    (`FOR UPDATE`), then the `private_link_redemptions` row.
    """

    async def record_join_use(self, session: AsyncSession, event_id: UUID, user_id: UUID) -> None:
        """Counts one use of the active private link the user redeemed, once per (link, user).

        A no-op when the use is already counted. Raises `PrivateLinkInvalid` when the link is no
        longer valid or its `max_uses` is reached.
        """
        ...
