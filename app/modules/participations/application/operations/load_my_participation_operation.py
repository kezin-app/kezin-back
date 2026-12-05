from datetime import datetime
from uuid import UUID

from app.common.contracts.event_facts import EventFacts
from app.modules.participations.application.dto import (
    MyParticipationDto,
    Relation,
    WaitlistPlaceDto,
)
from app.modules.participations.domain.entities import Participation, Restriction, WaitingEntry
from app.modules.participations.domain.enums import ParticipationStatus
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository
from app.modules.participations.domain.rules.confirmation_window import (
    confirmation_opens_at,
    is_late_withdrawal,
)
from app.modules.participations.domain.rules.join_rules import join_mode


def _relation(participation: Participation | None, waiting: WaitingEntry | None) -> Relation:
    if waiting is not None:
        return Relation.WAITLISTED  # also a request approved while full (Q-PARTICIPATIONS-4)
    if participation is not None and participation.status is ParticipationStatus.GOING:
        return Relation.GOING
    if participation is not None and participation.status is ParticipationStatus.PENDING:
        return Relation.PENDING
    return Relation.NONE


def latest_ending(restrictions: list[Restriction]) -> Restriction | None:
    """When several restrictions are active, the one ending last; open-ended wins (AD-17)."""
    if not restrictions:
        return None
    open_ended = [restriction for restriction in restrictions if restriction.ends_at is None]
    if open_ended:
        return max(open_ended, key=lambda restriction: restriction.applied_at)
    return max(restrictions, key=lambda restriction: restriction.ends_at or restriction.applied_at)


async def load_my_participation(
    participations: ParticipationRepository, event: EventFacts, user_id: UUID, now: datetime
) -> MyParticipationDto:
    """The caller's own state on an event (`ParticipationMeResponse`). The caller has already
    decided that the user may see the event."""
    event_id = event.event_id
    latest = await participations.get_latest_participation(event_id, user_id)
    waiting = (await participations.list_waiting_entries_of_user(user_id, [event_id])).get(event_id)
    relation = Relation.ORGANIZER if event.organizer_id == user_id else _relation(latest, waiting)
    counter = await participations.get_counter(event_id)
    start_at = counter.start_at if counter is not None else event.start_at
    change_at = (
        counter.last_material_change_at if counter is not None else event.last_material_change_at
    )
    restriction = latest_ending(list(await participations.list_active_restrictions(user_id, now)))
    confirmation = None
    if relation is Relation.GOING and latest is not None:
        confirmation = (await participations.get_confirmations([latest.id])).get(latest.id)
    return MyParticipationDto(
        event_id=event_id,
        relation=relation,
        participation=latest,
        join_mode=join_mode(event, restricted=restriction is not None),
        waitlist=None
        if waiting is None
        else WaitlistPlaceDto(
            waitlist_entry_id=waiting.id,
            position=waiting.position,
            joined_at=waiting.created_at,
        ),
        confirmation=confirmation,
        confirmation_opens_at=confirmation_opens_at(start_at),
        confirmation_closes_at=start_at,
        leave_is_late_withdrawal=relation is Relation.GOING
        and now < start_at
        and is_late_withdrawal(now=now, start_at=start_at, last_material_change_at=change_at),
        restriction=restriction,
    )
