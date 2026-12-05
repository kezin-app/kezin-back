"""INTERIM (epic 3): stands in for events `EventReader` until the events epic. Extended by
epic 20 (notifications), which also calls `get_events`, `get_viewer_summaries` and
`list_recommended_event_ids`.

No event exists yet, so nobody organizes an upcoming event, an event id is unknown (the staff
event-id search, admin foundation story 13-6, finds nobody), no summary exists and nothing is
recommended, so every method answers truthfully.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime
from uuid import UUID

from app.common.contracts.event_facts import EventFacts, EventViewerSummary


class EmptyEventReader:
    """INTERIM (epic 3): stands in for events `EventReader` until the events epic (extended by
    epic 20)."""

    async def get_event(self, event_id: UUID) -> EventFacts | None:
        return None

    async def get_events(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventFacts]:
        return {}

    async def list_upcoming_event_ids_by_organizer(self, organizer_id: UUID) -> Sequence[UUID]:
        return ()

    async def get_viewer_summaries(
        self, event_ids: Sequence[UUID], viewer_id: UUID, language: str
    ) -> Mapping[UUID, EventViewerSummary]:
        return {}

    async def list_recommended_event_ids(
        self,
        city_id: UUID,
        category_ids: Sequence[UUID],
        starting_after: datetime,
        limit: int,
    ) -> Sequence[UUID]:
        return ()
