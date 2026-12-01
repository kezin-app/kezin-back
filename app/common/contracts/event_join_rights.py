"""Event join right port. Owner: invitations. Consumers: participations, events.

Events uses it for the audience `restricted` on a Private Event page: any holder of a valid join
right, besides pending and waitlisted users (BRQ-07 S3.3, S4.2, S5.2, AC11-AC13; BRQ-12 A10).
Until the invitations epic, events binds it to an `INTERIM (epic 14)` adapter. The invitations
epic adds `PrivateLinkUseService` to this file.
"""

from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID


@dataclass(frozen=True)
class JoinRight:
    granted: bool
    via: Literal["invitation", "private_link"] | None


class EventJoinRightReader(Protocol):
    async def get_join_right(self, event_id: UUID, user_id: UUID) -> JoinRight: ...

    # granted = an active in-app invitation to the user, or a still-active private link the user
    # redeemed
