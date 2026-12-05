from datetime import datetime
from uuid import UUID

from app.common.contracts.participation_terms import (
    CapacityBelowParticipantsError,
    EventAudienceSnapshot,
)
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.operations.free_seat_operation import (
    promote_waitlist_request,
)
from app.modules.participations.application.operations.snapshot_audience_operation import (
    snapshot_audience,
)
from app.modules.participations.domain.entities import EventCounter
from app.modules.participations.domain.events import process_event_start_request
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository


class ApplyEventTermsUseCase:
    """`ParticipationTermsService.apply_event_terms` (BRQ-05 R3, R6, A8, AC8; AD-3, AD-16).

    Runs in the events transaction (publish, resume, edit) after events locked its own row; it
    never commits. The first call creates the counter row; later calls update capacity, start,
    end and the material-change time and never touch `going_count`, so the seats survive a
    freeze and a resume. A capacity below the going participants raises
    `CapacityBelowParticipantsError` before anything is written. A new or moved start requests
    the start job; a capacity increase requests the Waitlist promotion.
    """

    def __init__(self, participations: ParticipationRepository, outbox: EventOutbox) -> None:
        self._participations = participations
        self._outbox = outbox

    async def execute(
        self,
        event_id: UUID,
        organizer_id: UUID,
        capacity: int,
        start_at: datetime,
        end_at: datetime,
        material_change_at: datetime | None,
    ) -> EventAudienceSnapshot:
        counter = await self._participations.lock_counter(event_id)
        if counter is None:
            await self._participations.add_counter(
                EventCounter(
                    event_id=event_id,
                    organizer_id=organizer_id,
                    capacity=capacity,
                    going_count=0,
                    start_at=start_at,
                    end_at=end_at,
                    last_material_change_at=material_change_at,
                    joinable=True,
                    going_count_at_start=None,
                    start_processed_at=None,
                    cancelled_at=None,
                )
            )
            await self._outbox.request_job(process_event_start_request(event_id, start_at))
            return await snapshot_audience(self._participations, event_id)
        if capacity - 1 < counter.going_count:
            raise CapacityBelowParticipantsError()
        await self._participations.update_counter_terms(
            event_id,
            capacity=capacity,
            start_at=start_at,
            end_at=end_at,
            material_change_at=material_change_at,
        )
        if start_at != counter.start_at:
            await self._outbox.request_job(process_event_start_request(event_id, start_at))
        if capacity > counter.capacity:
            await self._outbox.request_job(promote_waitlist_request(counter))
        return await snapshot_audience(self._participations, event_id)
