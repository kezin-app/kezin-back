from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.events.domain.entities import (
    EventMembershipFacts,
    EventPhoto,
    EventReadRecord,
    ExportedEvent,
    OrganizerStatsRecord,
)


class EventRepository(Protocol):
    async def get_membership_facts(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, EventMembershipFacts]:
        """The facts of the events that exist and are not deleted; unknown ids are absent."""
        ...

    async def get_read_records(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventReadRecord]:
        """The `EventReader` columns of the events that exist and are not deleted."""
        ...

    async def list_photos(self, event_ids: Sequence[UUID]) -> Mapping[UUID, Sequence[EventPhoto]]:
        """Photos in cover order (position ascending); an event without photos is absent."""
        ...

    async def list_upcoming_ids_by_organizer(
        self, organizer_id: UUID, now: datetime
    ) -> Sequence[UUID]:
        """Events of the organizer that have not started and are not deleted: under review,
        published, hidden, and returned drafts that were published once."""
        ...

    async def list_recommended_ids(
        self,
        city_id: UUID,
        category_ids: Sequence[UUID],
        starting_after: datetime,
        limit: int,
    ) -> Sequence[UUID]:
        """Published Public events in the city and categories starting after the moment,
        soonest first."""
        ...

    async def get_organizer_stats(
        self, organizer_ids: Sequence[UUID], since: datetime
    ) -> Mapping[UUID, OrganizerStatsRecord]:
        """Counts per organizer; the cancellation counts cover `cancelled_at >= since`."""
        ...

    async def count_upcoming_public_by_place(
        self, place_ids: Sequence[UUID], now: datetime
    ) -> Mapping[UUID, int]: ...

    async def count_upcoming_public_by_category(
        self, city_id: UUID, now: datetime
    ) -> Mapping[UUID, int]: ...

    async def list_for_export(self, user_id: UUID) -> Sequence[ExportedEvent]:
        """Events organized by the user, deleted ones excluded, with their edit history."""
        ...

    async def list_saved_for_export(self, user_id: UUID) -> Sequence[tuple[UUID, datetime]]:
        """`(event_id, saved_at)` of the user's saves, newest first."""
        ...
