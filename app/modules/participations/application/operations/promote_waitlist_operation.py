from datetime import datetime
from uuid import uuid4

from app.common.events.outbox import EventOutbox
from app.modules.participations.domain.entities import EventCounter, Participation, WaitingEntry
from app.modules.participations.domain.enums import JoinPath, ParticipationStatus, WaitlistStatus
from app.modules.participations.domain.events import (
    participation_joined_event,
    waitlist_promoted_event,
)
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository


async def promote_waitlist(
    participations: ParticipationRepository,
    outbox: EventOutbox,
    counter: EventCounter,
    now: datetime,
) -> int:
    """Fills the free participant seats from the head of the Waitlist; returns the promotions.

    The caller holds the counter row lock (`lock_counter`) and passes the counter read under it,
    so promotions, joins and leaves of one event are serialized and never overbook (BRQ-05 R2,
    A6, AC7). Nothing is promoted when the event is frozen or has started: the facts are
    re-checked here, at fire time (`_lifecycle.md`). The head is the priority entries first,
    then request time (R4). A priority entry completes its approved request; any other entry
    gets a new `going` participation. Each promotion emits `waitlist.promoted` and
    `participation.joined` (promotion). Used by the promotion job, and later by approve-while-
    full, manual promotion and release; it does not call the occupy-seat operation.
    """
    if not counter.joinable or now >= counter.start_at:
        return 0
    promoted = 0
    for _ in range(counter.seats_left):
        head = await participations.get_waiting_head(counter.event_id)
        if head is None:
            break
        participation = await _seat(participations, head, now)
        await participations.add_going(counter.event_id)
        await participations.close_waiting_entry(head.id, WaitlistStatus.PROMOTED, now)
        await outbox.emit(
            waitlist_promoted_event(
                head, participation, promoted_at=now, confirm_by=counter.start_at
            )
        )
        await outbox.emit(
            participation_joined_event(
                participation, joined_at=now, event_start_at=counter.start_at
            )
        )
        promoted += 1
    return promoted


async def _seat(
    participations: ParticipationRepository, entry: WaitingEntry, now: datetime
) -> Participation:
    if entry.participation_id is not None:
        return await participations.complete_promoted_request(entry.participation_id, now)
    participation = Participation(
        id=uuid4(),
        event_id=entry.event_id,
        user_id=entry.user_id,
        status=ParticipationStatus.GOING,
        join_path=JoinPath.WAITLIST_PROMOTION,
        via_reliability_restriction=False,
        requested_at=None,
        decision=None,
        decided_by=None,
        decided_at=None,
        expiry_reason=None,
        joined_at=now,
        left_at=None,
        end_reason=None,
        late_withdrawal=False,
        created_at=now,
    )
    await participations.add_participation(participation)
    return participation
