from datetime import datetime

from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.modules.participations.domain.entities import EventCounter, Participation
from app.modules.participations.domain.enums import ConfirmationStatus, EndReason
from app.modules.participations.domain.events import (
    PROMOTE_WAITLIST_JOB_NAME,
    participation_ended_event,
)
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository
from app.modules.participations.domain.rules.confirmation_window import (
    is_after_organizer_change,
)


def promote_waitlist_request(counter: EventCounter) -> JobRequest:
    """The promotion job request of a freed seat (BRQ-05 R4; D-P4). One waiting request per event:
    a later free seat in the same window is promoted by the same run."""
    return JobRequest(
        job_name=PROMOTE_WAITLIST_JOB_NAME,
        args={"event_id": counter.event_id},
        queueing_lock=f"{PROMOTE_WAITLIST_JOB_NAME}:{counter.event_id}",
    )


async def free_seat(
    participations: ParticipationRepository,
    outbox: EventOutbox,
    counter: EventCounter,
    participation: Participation,
    end_reason: EndReason,
    now: datetime,
    *,
    late_withdrawal: bool = False,
) -> Participation:
    """Ends a `going` participation, frees its seat, emits `participation.ended` and requests the
    Waitlist promotion in the same transaction.

    The caller holds the counter row lock and has checked that the participation is `going`.
    `after_organizer_change` comes from the locked counter row, never from an asynchronous copy
    (adversary F7). Shared by leave, and later release, moderation, block and account closure.
    """
    confirmation = (await participations.get_confirmations([participation.id])).get(
        participation.id
    )
    ended = await participations.end_participation(
        participation.id, end_reason=end_reason, late_withdrawal=late_withdrawal, now=now
    )
    await participations.remove_going(counter.event_id)
    await outbox.emit(
        participation_ended_event(
            ended,
            was_confirmed=confirmation is not None
            and confirmation.status is ConfirmationStatus.CONFIRMED,
            after_organizer_change=is_after_organizer_change(
                now=now, last_material_change_at=counter.last_material_change_at
            ),
            ended_at=now,
        )
    )
    await outbox.request_job(promote_waitlist_request(counter))
    return ended
