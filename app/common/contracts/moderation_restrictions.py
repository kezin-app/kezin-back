"""Moderation restriction port. Owner: reports. Consumer: events (organizing restriction).

Only `no_public_event_creation` is read through this port; `approval_only_joining` and
`invitation_cooldown` reach participations and invitations as event projections (AD-17).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID


@dataclass(frozen=True)
class ActiveRestriction:
    kind: Literal["no_public_event_creation"]
    action_id: UUID
    case_id: UUID
    ends_at: datetime | None


class ModerationRestrictionReader(Protocol):
    async def get_active_restriction(
        self, user_id: UUID, kind: str
    ) -> ActiveRestriction | None: ...
