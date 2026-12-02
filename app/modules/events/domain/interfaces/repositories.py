from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.events.domain.entities import (
    Event,
    EventMembershipFacts,
    EventPhoto,
    EventStateTransition,
    FeedCriteria,
    StateColumns,
)
from app.modules.events.domain.enums import EventState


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


class EventLifecycleRepository(Protocol):
    """The write side of the `events` aggregate. Nothing here commits; the use case owns the
    transaction. `write_state` is the only method that writes `events.state` after the insert."""

    async def insert_event(self, event: Event) -> bool:
        """Insert the event as a never-published draft; False when the organizer already has an
        event with the same `client_draft_id` (the unique constraint decides, nothing is raised)."""
        ...

    async def get_event(self, event_id: UUID, *, for_update: bool = False) -> Event | None:
        """The event unless it is soft-deleted; `for_update` takes the row lock."""
        ...

    async def get_event_by_client_draft_id(
        self, organizer_id: UUID, client_draft_id: UUID
    ) -> Event | None: ...

    async def insert_photos(self, photos: Sequence[EventPhoto]) -> None: ...

    async def list_photos(self, event_id: UUID) -> Sequence[EventPhoto]:
        """The photo rows of an event in cover order (position ascending)."""
        ...

    async def write_state(
        self, event_id: UUID, state: EventState, columns: StateColumns, updated_at: datetime
    ) -> None: ...

    async def insert_transition(self, transition: EventStateTransition) -> None: ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...
