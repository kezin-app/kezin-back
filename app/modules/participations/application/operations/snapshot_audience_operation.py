from uuid import UUID

from app.common.contracts.participation_terms import EventAudienceSnapshot
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository


async def snapshot_audience(
    participations: ParticipationRepository, event_id: UUID
) -> EventAudienceSnapshot:
    """Who events notifies about a change of the event (BRQ-04 A9, R8, S3.2; AD-16): going
    participants (the Organizer is never a row), waiting entries in queue order, pending
    requests. Read in the caller's transaction, after the counter lock."""
    going = await participations.list_going(event_id)
    return EventAudienceSnapshot(
        joined_user_ids=tuple(participant.user_id for participant in going),
        waitlisted_user_ids=tuple(await participations.list_waiting_user_ids(event_id)),
        pending_user_ids=tuple(await participations.list_pending_user_ids(event_id)),
    )
