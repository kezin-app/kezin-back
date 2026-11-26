"""Organizer event statistics port. Owner: events. Consumer: users (profile stats).

Until the events epic, users binds it to an interim adapter with zero events.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class OrganizerEventStats:
    events_created: int  # ever published, not deleted (Decision Q-EVENTS-5, DECISIONS.md)
    events_held: int  # completed
    cancellations_90d: int  # counted cancellations in the last 90 days, plus A8 cases
    force_majeure_cancellations_90d: int


class OrganizerEventStatsReader(Protocol):
    async def get_stats(self, user_ids: Sequence[UUID]) -> Mapping[UUID, OrganizerEventStats]: ...
