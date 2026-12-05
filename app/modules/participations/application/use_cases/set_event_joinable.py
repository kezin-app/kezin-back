from uuid import UUID

from app.common.contracts.participation_terms import EventAudienceSnapshot
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.operations.free_seat_operation import (
    promote_waitlist_request,
)
from app.modules.participations.application.operations.snapshot_audience_operation import (
    snapshot_audience,
)
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository

_NO_AUDIENCE = EventAudienceSnapshot(
    joined_user_ids=(), waitlisted_user_ids=(), pending_user_ids=()
)


class SetEventJoinableUseCase:
    """`ParticipationTermsService.set_joinable` (BRQ-13 A6; BRQ-04 S3; AD-16).

    Runs in the events transaction (publish, unpublish, hide, cancel); never commits. False
    freezes joins, requests, Waitlist entries and promotions from the commit on, because every
    such use case locks the counter row and re-checks `joinable`; rows are kept. True resumes
    them and requests the promotion that the freeze held back. An event never published has no
    counter row and no audience.
    """

    def __init__(self, participations: ParticipationRepository, outbox: EventOutbox) -> None:
        self._participations = participations
        self._outbox = outbox

    async def execute(self, event_id: UUID, joinable: bool) -> EventAudienceSnapshot:
        counter = await self._participations.lock_counter(event_id)
        if counter is None:
            return _NO_AUDIENCE
        if counter.joinable != joinable:
            await self._participations.set_counter_joinable(event_id, joinable)
            if joinable:
                await self._outbox.request_job(promote_waitlist_request(counter))
        return await snapshot_audience(self._participations, event_id)
