"""INTERIM (epic 3): stands in for events `EventReader` until the events epic.

No event exists yet, so nobody organizes an upcoming event and an event id is unknown (the staff
event-id search, admin foundation story 13-6, finds nobody). The methods users does not call
raise `NotImplementedError`.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime
from uuid import UUID

from app.common.contracts.event_facts import EventFacts, EventViewerSummary

_NOT_IN_INTERIM = "EventReader.{method} arrives with the events epic"


class EmptyEventReader:
    """INTERIM (epic 3): stands in for events `EventReader` until the events epic."""

    async def get_event(self, event_id: UUID) -> EventFacts | None:
        return None

    async def get_events(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventFacts]:
        raise NotImplementedError(_NOT_IN_INTERIM.format(method="get_events"))

    async def list_upcoming_event_ids_by_organizer(self, organizer_id: UUID) -> Sequence[UUID]:
        return ()

    async def get_viewer_summaries(
        self, event_ids: Sequence[UUID], viewer_id: UUID, language: str
    ) -> Mapping[UUID, EventViewerSummary]:
        raise NotImplementedError(_NOT_IN_INTERIM.format(method="get_viewer_summaries"))

    async def list_recommended_event_ids(
        self,
        city_id: UUID,
        category_ids: Sequence[UUID],
        starting_after: datetime,
        limit: int,
    ) -> Sequence[UUID]:
        raise NotImplementedError(_NOT_IN_INTERIM.format(method="list_recommended_event_ids"))
