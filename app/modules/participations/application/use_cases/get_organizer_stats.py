from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.modules.participations.application.dto import OrganizerStatsDto
from app.modules.participations.application.operations.load_organized_event_operation import (
    load_organized_event,
)
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository
from app.modules.participations.domain.rules.confirmation_window import (
    confirmation_opens_at,
    release_allowed_from,
)


class GetOrganizerStatsUseCase:
    """`participations_get_organizer_stats` (BRQ-05 4.2, S4 steps 2-3, R6, R7, R8, AC9).

    Organizer only. Capacity, start and the going count come from the counter row; before the
    first `apply_event_terms` there is none, and the event's own capacity and start with zero
    counts are answered. Unconfirmed = going without a current confirmation (none or reset).
    Read only.
    """

    def __init__(
        self,
        participations: ParticipationRepository,
        events: EventReader,
        clock: Clock = utc_now,
    ) -> None:
        self._participations = participations
        self._events = events
        self._clock = clock

    async def execute(self, user_id: UUID, event_id: UUID) -> OrganizerStatsDto:
        event = await load_organized_event(self._events, event_id, user_id)
        counter = await self._participations.get_counter(event_id)
        tallies = (await self._participations.get_tallies([event_id]))[event_id]
        capacity = counter.capacity if counter is not None else event.capacity
        start_at = counter.start_at if counter is not None else event.start_at
        going = counter.going_count if counter is not None else 0
        participant_seats = capacity - 1
        return OrganizerStatsDto(
            capacity=capacity,
            participant_seats=participant_seats,
            going_count=going,
            seats_left=max(participant_seats - going, 0),
            confirmed_count=tallies.confirmed_count,
            unconfirmed_count=max(going - tallies.confirmed_count, 0),
            pending_request_count=tallies.pending_count,
            waitlist_count=tallies.waitlist_count,
            confirmation_opens_at=confirmation_opens_at(start_at),
            confirmation_closes_at=start_at,
            release_unconfirmed_from=release_allowed_from(start_at),
        )
