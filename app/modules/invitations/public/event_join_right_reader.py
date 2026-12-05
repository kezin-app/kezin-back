from collections.abc import Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_join_rights import JoinRight
from app.modules.invitations.domain.interfaces.repositories import (
    InvitationRepository,
    PrivateLinkRepository,
)
from app.modules.invitations.domain.rules.private_link_validity import LinkVerdict, judge_link


class InvitationsEventJoinRightReader:
    """`EventJoinRightReader`: a join right is an active in-app invitation or a still-valid
    private link the user redeemed (BRQ-07 R3, S3.3, S4.2, S5.2; BRQ-12 A10).

    The event is read live: a right is not granted while the event is frozen, cancelled, started
    or gone (D-I2; AD-16). An invitation wins over a link as the reported `via`.
    """

    def __init__(
        self,
        session: AsyncSession,
        events: EventReader,
        invitations_for: Callable[[AsyncSession], InvitationRepository],
        links_for: Callable[[AsyncSession], PrivateLinkRepository],
        clock: Clock = utc_now,
    ) -> None:
        self._session = session
        self._events = events
        self._invitations = invitations_for(session)
        self._links = links_for(session)
        self._clock = clock

    async def get_join_right(self, event_id: UUID, user_id: UUID) -> JoinRight:
        event = await self._events.get_event(event_id)
        now = self._clock()
        if event is None or event.state != "published" or now >= event.start_at:
            return JoinRight(granted=False, via=None)
        if await self._invitations.has_active_invitation(event_id, user_id):
            return JoinRight(granted=True, via="invitation")
        link = await self._links.get_redeemed_active_link(event_id, user_id)
        if link is not None:
            verdict = judge_link(
                status=link.status,
                expires_at=link.expires_at,
                max_uses=link.max_uses,
                uses_count=link.uses_count,
                event_start_at=event.start_at,
                event_state=event.state,
                now=now,
            )
            if verdict is LinkVerdict.USABLE:
                return JoinRight(granted=True, via="private_link")
        return JoinRight(granted=False, via=None)
