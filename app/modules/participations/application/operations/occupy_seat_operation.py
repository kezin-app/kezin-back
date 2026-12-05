from datetime import datetime
from uuid import UUID, uuid4

from app.common.events.outbox import EventOutbox
from app.modules.participations.domain.entities import EventCounter, Participation
from app.modules.participations.domain.enums import JoinPath, ParticipationStatus
from app.modules.participations.domain.events import participation_joined_event
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository


async def occupy_seat(
    participations: ParticipationRepository,
    outbox: EventOutbox,
    counter: EventCounter,
    user_id: UUID,
    join_path: JoinPath,
    now: datetime,
) -> Participation:
    """Creates a `going` participation on a free seat and emits `participation.joined`.

    The caller holds the counter row lock (`lock_counter`) and has checked that a seat is free;
    the counter's CHECK (`going_count <= capacity - 1`) is the last guard against overbooking
    (BRQ-05 R2, AC7). Shared by the join, and later the approval, promotion and scanner join.
    """
    participation = Participation(
        id=uuid4(),
        event_id=counter.event_id,
        user_id=user_id,
        status=ParticipationStatus.GOING,
        join_path=join_path,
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
    await participations.add_going(counter.event_id)
    await outbox.emit(
        participation_joined_event(participation, joined_at=now, event_start_at=counter.start_at)
    )
    return participation
