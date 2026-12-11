from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from app.modules.events.domain.entities import (
    AdminEventSearch,
    Event,
    EventChange,
    EventPhoto,
    EventReadRecord,
    EventStateTransition,
    ExportedEvent,
    FeedCriteria,
    OrganizerStatsRecord,
    SavedEventRef,
    StateColumns,
)
from app.modules.events.domain.enums import EventState, SavedSortKey


class EventRepository(Protocol):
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

    async def search_admin_event_ids(self, search: AdminEventSearch) -> tuple[Sequence[UUID], int]:
        """One page of event ids matching the staff filters, and the total; every state and
        type, soft-deleted rows excluded. `sort_key` is one of `ADMIN_SORT_KEYS`."""
        ...

    async def list_transitions(self, event_id: UUID) -> Sequence[EventStateTransition]:
        """The state history of an event, oldest first."""
        ...

    async def list_changes(self, event_id: UUID) -> Sequence[EventChange]:
        """The saved schedule and place changes of an event, oldest first."""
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

    async def select_upcoming_public_ids_at_place(
        self,
        place_id: UUID,
        now: datetime,
        excluded_organizer_ids: Collection[UUID],
        *,
        offset: int,
        limit: int,
    ) -> tuple[Sequence[UUID], int]:
        """One page of the published Public Events at a place that have not started, by start
        time, and their total; the events of the excluded organizers are left out of both."""
        ...

    async def count_upcoming_public_by_category(
        self, city_id: UUID, now: datetime
    ) -> Mapping[UUID, int]: ...

    async def list_for_export(self, user_id: UUID) -> Sequence[ExportedEvent]:
        """Events organized by the user, deleted ones excluded, with their edit history."""
        ...

    async def list_saved_for_export(self, user_id: UUID) -> Sequence[tuple[UUID, datetime]]:
        """`(event_id, saved_at)` of the user's saves, newest first."""
        ...


class EventLifecycleRepository(Protocol):
    """The write side of the `events` aggregate. Nothing here commits; the use case owns the
    transaction. `write_state` is the only method that writes `events.state` after the insert."""

    async def insert_event(self, event: Event) -> bool:
        """Insert the event as a never-published draft; False when the organizer already has an
        event with the same `client_draft_id` (the unique constraint decides, nothing is raised)."""
        ...

    async def get_event(
        self, event_id: UUID, *, for_update: bool = False, skip_locked: bool = False
    ) -> Event | None:
        """The event unless it is soft-deleted; `for_update` takes the row lock, and with
        `skip_locked` a row another transaction holds reads as missing."""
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

    async def list_organizer_event_ids(
        self,
        organizer_id: UUID,
        states: Sequence[EventState],
        *,
        account_status_drafts_only: bool = False,
    ) -> Sequence[UUID]:
        """Ids of the organizer's events that are not soft-deleted and are in one of `states`,
        by start; `account_status_drafts_only` keeps only `unpublished_by_account_status` rows."""
        ...

    async def get_latest_change(
        self, event_id: UUID, at_or_before: datetime, *, for_update: bool = False
    ) -> EventChange | None:
        """The event's newest `event_changes` row saved at or before `at_or_before`."""
        ...

    async def list_start_due(self, now: datetime, limit: int) -> Sequence[UUID]:
        """Published events whose start has come and whose `started` was not emitted, oldest
        start first."""
        ...

    async def list_completion_due(self, ended_before: datetime, limit: int) -> Sequence[UUID]:
        """Published events that ended at or before `ended_before`, oldest end first."""
        ...

    async def delete_photo(self, photo_id: UUID) -> None:
        """Deletes one `event_photos` row; the others keep their positions (the cover is the
        visible photo with the lowest position)."""
        ...

    async def list_upcoming_ids_at_place(
        self, place_id: UUID, states: Sequence[EventState], now: datetime
    ) -> Sequence[UUID]:
        """Events at a catalog place in one of `states` that have not started, by start."""
        ...

    async def mark_started(self, event_id: UUID, started_at: datetime) -> None:
        """Sets `started_emitted_at` (not a state change)."""
        ...

    async def write_change_leave_count(
        self, change_id: UUID, left_after_change_count: int, counted_as_cancellation: bool
    ) -> None: ...


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...
