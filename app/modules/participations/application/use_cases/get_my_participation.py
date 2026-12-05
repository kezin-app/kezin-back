from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_join_rights import EventJoinRightReader
from app.modules.participations.application.dto import MyParticipationDto, Relation
from app.modules.participations.application.operations.load_my_participation_operation import (
    load_my_participation,
)
from app.modules.participations.domain.exceptions import EventNotFoundError
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository
from app.modules.participations.domain.rules.join_rules import PRIVATE

# States in which only the Organizer sees the event.
_ORGANIZER_ONLY_STATES = frozenset({"draft", "under_review"})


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
        state = await load_my_participation(self._participations, event, user_id, now)
        if state.relation is not Relation.ORGANIZER:
            if event.state in _ORGANIZER_ONLY_STATES:
                raise EventNotFoundError
            if await self._blocks.has_blocked(event.organizer_id, user_id):
                raise EventNotFoundError
            if event.type == PRIVATE and state.relation is Relation.NONE:
                right = await self._join_rights.get_join_right(event_id, user_id)
                if not right.granted:
                    raise EventNotFoundError
        return state
