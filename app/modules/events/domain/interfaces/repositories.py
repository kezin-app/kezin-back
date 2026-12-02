from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.events.domain.entities import (
    Event,
    EventChange,
    EventMembershipFacts,
    EventPhoto,
    EventStateTransition,
    StateColumns,
)
from app.modules.events.domain.enums import EventState


class EventRepository(Protocol):
    async def get_membership_facts(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, EventMembershipFacts]:
        """The facts of the events that exist and are not deleted; unknown ids are absent."""
        ...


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

    async def list_overdue_reviews(self, now: datetime, limit: int) -> Sequence[tuple[UUID, int]]:
        """(event id, review round) of events in review past their 24 h limit that are not
        `always_review`, oldest first."""
        ...

    async def find_photo_by_media_id(self, media_id: UUID) -> EventPhoto | None: ...

    async def write_event_content(self, event: Event) -> None:
        """Writes the fields an edit may change (never `state` or the review columns)."""
        ...

    async def replace_photos(self, event_id: UUID, photos: Sequence[EventPhoto]) -> None:
        """Replaces the whole photo list, in the given order."""
        ...

    async def insert_change(self, change: EventChange) -> None: ...

    async def soft_delete_event(self, event_id: UUID, deleted_at: datetime) -> None:
        """Marks a never-published event deleted (events.md §2 `deleted_never_published`)."""
        ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...
