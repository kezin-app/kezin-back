from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventReader, EventRefValue
from app.common.contracts.event_membership import EventMembershipReader
from app.modules.invitations.application.dto import PrivateLinkOpenDto
from app.modules.invitations.application.operations.resolve_private_link_operation import (
    resolve_private_link,
)
from app.modules.invitations.domain.exceptions import EventNotFoundError
from app.modules.invitations.domain.interfaces.integrations import PrivateLinkTokenCodec
from app.modules.invitations.domain.interfaces.repositories import PrivateLinkRepository, UnitOfWork


class RedeemPrivateLinkUseCase:
    """`invitations_redeem_private_link` (BRQ-07 S3 step 3, S5 steps 1-2, R3, R6, R11, A3, A8,
    AC5, AC6, AC10, AC11, AC15; BRQ-05 R12, A4; BRQ-12 S3 step 2, A9, A11, AC8; BRQ-11 R6).

    Records the join right (one redemption per user and link) and never a use: a use is counted
    when participations accepts the Join (Q-INVITATIONS-1). An Organizer who blocked the caller
    gives EVENT_NOT_FOUND. A caller who already organizes or participates gets `already_member`
    and no redemption.
    """

    def __init__(
        self,
        events: EventReader,
        membership: EventMembershipReader,
        blocks: BlockReader,
        links: PrivateLinkRepository,
        codec: PrivateLinkTokenCodec,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._events = events
        self._membership = membership
        self._blocks = blocks
        self._links = links
        self._codec = codec
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, token: str, user_id: UUID) -> PrivateLinkOpenDto:
        now = self._clock()
        resolved = await resolve_private_link(
            token=token,
            codec=self._codec,
            links=self._links,
            events=self._events,
            unit_of_work=self._unit_of_work,
            now=now,
        )
        event = resolved.event
        if resolved.cancelled:
            return PrivateLinkOpenDto(state="cancelled", title=event.title)
        if await self._blocks.has_blocked(event.organizer_id, user_id):
            raise EventNotFoundError
        already_member = event.organizer_id == user_id or await self._membership.is_joined(
            event.event_id, user_id
        )
        if not already_member:
            await self._links.record_redemption(
                link_id=resolved.link.id, user_id=user_id, event_id=event.event_id, now=now
            )
            await self._unit_of_work.commit()
        return PrivateLinkOpenDto(
            state="accepted",
            title=event.title,
            event=EventRefValue(
                event_id=event.event_id,
                title=event.title,
                type=event.type,
                state=event.state,
                start_at=event.start_at,
                end_at=event.end_at,
            ),
            already_member=already_member,
        )
