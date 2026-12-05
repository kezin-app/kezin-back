from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_join_rights import EventJoinRightReader
from app.common.contracts.event_membership import EventMembershipReader
from app.modules.events.application.operations.resolve_event_audience_operation import (
    resolve_event_audience,
)
from app.modules.events.domain.interfaces.repositories import EventRepository, UnitOfWork


class SaveEventUseCase:
    """`events_save_event` (events.yaml; Decision Q-SAVE; BRQ-03 S1.4, A5; BRQ-04 R12).

    Only an event the user may open (the rule of the event page) can be saved; any other answers
    EVENT_NOT_FOUND, so a Private Event the user cannot open is never confirmed. Saving twice
    changes nothing.
    """

    def __init__(
        self,
        *,
        events: EventRepository,
        membership: EventMembershipReader,
        blocks: BlockReader,
        join_rights: EventJoinRightReader,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._events = events
        self._membership = membership
        self._blocks = blocks
        self._join_rights = join_rights
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, event_id: UUID, user_id: UUID) -> None:
        await resolve_event_audience(
            events=self._events,
            membership=self._membership,
            blocks=self._blocks,
            join_rights=self._join_rights,
            event_id=event_id,
            viewer_id=user_id,
        )
        await self._events.add_save(user_id, event_id, self._clock())
        await self._unit_of_work.commit()
