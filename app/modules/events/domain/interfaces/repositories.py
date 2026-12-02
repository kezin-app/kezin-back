from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.events.domain.entities import (
    Event,
    EventMembershipFacts,
    EventPhoto,
    FeedCriteria,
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
