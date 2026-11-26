"""INTERIM (epic 3): stands in for events `OrganizerEventStatsReader` until the events epic.

No event exists yet: every user has created, held and cancelled zero events.
"""

from collections.abc import Mapping, Sequence
from uuid import UUID

from app.common.contracts.organizer_event_stats import OrganizerEventStats

_NO_EVENTS = OrganizerEventStats(
    events_created=0, events_held=0, cancellations_90d=0, force_majeure_cancellations_90d=0
)


class EmptyOrganizerEventStatsReader:
    """INTERIM (epic 3): stands in for events `OrganizerEventStatsReader` until the events
    epic."""

    async def get_stats(self, user_ids: Sequence[UUID]) -> Mapping[UUID, OrganizerEventStats]:
        return {user_id: _NO_EVENTS for user_id in user_ids}
