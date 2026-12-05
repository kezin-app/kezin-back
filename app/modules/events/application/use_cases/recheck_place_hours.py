from app.common.clock import Clock, utc_now
from app.common.contracts.place_catalog import PlaceAvailabilityStatus, PlaceCatalogReader
from app.common.events.outbox import EventOutbox
from app.modules.events.application.dto import PlaceUpdatedCommand
from app.modules.events.domain.enums import EventState
from app.modules.events.domain.events import event_place_hours_conflict_detected_event
from app.modules.events.domain.interfaces.repositories import EventLifecycleRepository

_CHECKED_STATES = (EventState.PUBLISHED, EventState.UNDER_REVIEW)
_CONFLICTS = frozenset({PlaceAvailabilityStatus.CLOSED, PlaceAvailabilityStatus.CLOSED_FOR_SEASON})


class RecheckPlaceHoursUseCase:
    """The consumer of `places.place.updated`: when the hours changed, each upcoming published or
    in-review event at the place is checked against the new hours, and one outside them emits
    `events.event.place_hours_conflict_detected` for the organizer (BRQ-04 A19, A20, AC16-AC18).
    The event itself does not change. It runs on the worker's session and never commits.
    """

    def __init__(
        self,
        repository: EventLifecycleRepository,
        places: PlaceCatalogReader,
        outbox: EventOutbox,
        clock: Clock = utc_now,
    ) -> None:
        self._repository = repository
        self._places = places
        self._outbox = outbox
        self._clock = clock

    async def execute(self, command: PlaceUpdatedCommand) -> int:
        """The number of conflicts emitted."""
        if not command.hours_changed:
            return 0
        now = self._clock()
        conflicts = 0
        for event_id in await self._repository.list_upcoming_ids_at_place(
            command.place_id, _CHECKED_STATES, now
        ):
            event = await self._repository.get_event(event_id)
            if event is None or event.location_place_id != command.place_id:
                continue
            status = await self._places.check_availability(
                command.place_id, event.start_at, event.end_at
            )
            if status not in _CONFLICTS:
                continue
            await self._outbox.emit(
                event_place_hours_conflict_detected_event(
                    event, place_id=command.place_id, detected_at=now
                )
            )
            conflicts += 1
        return conflicts
