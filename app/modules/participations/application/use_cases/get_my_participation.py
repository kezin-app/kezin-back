from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_join_rights import EventJoinRightReader
from app.modules.participations.application.dto import (
    MyParticipationDto,
    Relation,
    WaitlistPlaceDto,
)
from app.modules.participations.domain.entities import Participation, Restriction, WaitingEntry
from app.modules.participations.domain.enums import ParticipationStatus
from app.modules.participations.domain.exceptions import EventNotFoundError
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository
from app.modules.participations.domain.rules.confirmation_window import (
    confirmation_opens_at,
    is_late_withdrawal,
)
from app.modules.participations.domain.rules.join_rules import PRIVATE, join_mode

# States in which only the Organizer sees the event.
_ORGANIZER_ONLY_STATES = frozenset({"draft", "under_review"})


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


class GetMyParticipationUseCase:
    """`participations_get_my_participation` (BRQ-05 S1, S2, S3, S4, A3, A4, A9, R7, R9; BRQ-02
    S3 step 3, R5). Only the caller's own data. An event the caller may not see, or whose
    Organizer blocked the caller, is EVENT_NOT_FOUND."""

    def __init__(
        self,
        participations: ParticipationRepository,
        events: EventReader,
        blocks: BlockReader,
        join_rights: EventJoinRightReader,
        clock: Clock = utc_now,
    ) -> None:
        self._participations = participations
        self._events = events
        self._blocks = blocks
        self._join_rights = join_rights
        self._clock = clock

    async def execute(self, user_id: UUID, event_id: UUID) -> MyParticipationDto:
        now = self._clock()
        event = await self._events.get_event(event_id)
        if event is None:
            raise EventNotFoundError
        is_organizer = event.organizer_id == user_id
        latest = await self._participations.get_latest_participation(event_id, user_id)
        waiting = (
            await self._participations.list_waiting_entries_of_user(user_id, [event_id])
        ).get(event_id)
        relation = Relation.ORGANIZER if is_organizer else _relation(latest, waiting)
        if not is_organizer:
            if event.state in _ORGANIZER_ONLY_STATES:
                raise EventNotFoundError
            if await self._blocks.has_blocked(event.organizer_id, user_id):
                raise EventNotFoundError
            if event.type == PRIVATE and relation is Relation.NONE:
                right = await self._join_rights.get_join_right(event_id, user_id)
                if not right.granted:
                    raise EventNotFoundError

        counter = await self._participations.get_counter(event_id)
        start_at = counter.start_at if counter is not None else event.start_at
        change_at = (
            counter.last_material_change_at
            if counter is not None
            else event.last_material_change_at
        )
        restriction = latest_ending(
            list(await self._participations.list_active_restrictions(user_id, now))
        )
        confirmation = None
        if relation is Relation.GOING and latest is not None:
            confirmation = (await self._participations.get_confirmations([latest.id])).get(
                latest.id
            )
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
