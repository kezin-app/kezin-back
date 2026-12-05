from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.events.domain.entities import (
    Event,
    EventMembershipFacts,
    EventPhoto,
    EventReadRecord,
    ExportedEvent,
    FeedCriteria,
    OrganizerStatsRecord,
    SavedEventRef,
)
from app.modules.events.domain.enums import SavedSortKey


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...


class EventRepository(Protocol):
    async def get_membership_facts(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, EventMembershipFacts]:
        """The facts of the events that exist and are not deleted; unknown ids are absent."""
        ...

    async def get_event(self, event_id: UUID) -> Event | None:
        """One event that is not deleted, whatever its state."""
        ...

    async def list_photos(self, event_id: UUID) -> Sequence[EventPhoto]:
        """The photos of one event in cover order (position ascending)."""
        ...

    async def is_saved(self, user_id: UUID, event_id: UUID) -> bool: ...

    async def select_feed_event_ids(
        self, criteria: FeedCriteria, *, offset: int = 0, limit: int | None = None
    ) -> Sequence[UUID]:
        """Ids of the events the criteria select, in feed order; all of them when `limit` is None."""
        ...

    async def count_feed_events(self, criteria: FeedCriteria) -> int:
        """How many events the criteria select (the same selection as `select_feed_event_ids`)."""
        ...

    async def get_events(self, event_ids: Sequence[UUID]) -> Mapping[UUID, Event]:
        """The events that exist and are not deleted; unknown ids are absent."""
        ...

    async def list_photos_for_events(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, Sequence[EventPhoto]]:
        """The photos of each event in cover order; an event without photos is absent."""
        ...

    async def get_saved_event_ids(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> frozenset[UUID]: ...

    async def add_save(self, user_id: UUID, event_id: UUID, saved_at: datetime) -> None:
        """Save an event for a user; saving it again changes nothing."""
        ...

    async def remove_save(self, user_id: UUID, event_id: UUID) -> None:
        """Remove a save; removing one that does not exist changes nothing."""
        ...

    async def list_saved_event_refs(
        self, user_id: UUID, *, sort_key: SavedSortKey, descending: bool
    ) -> Sequence[SavedEventRef]:
        """The user's saved events that exist, are not deleted and are not draft, under review or
        hidden, ordered by start or by save time (event id breaks ties)."""
        ...

    async def get_read_records(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventReadRecord]:
        """The `EventReader` columns of the events that exist and are not deleted."""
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
