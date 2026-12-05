from collections.abc import Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_join_rights import PrivateLinkInvalid
from app.modules.invitations.domain.interfaces.repositories import PrivateLinkRepository
from app.modules.invitations.domain.rules.private_link_validity import LinkVerdict, judge_link


class InvitationsPrivateLinkUseService:
    """`PrivateLinkUseService`: counts one use of the active private link the user redeemed, once
    per (link, user), in the caller's join transaction (BRQ-12 4.7, A10; BRQ-07 R11, AC5;
    Q-INVITATIONS-1).

    Lock order after the caller's event counter row: the `private_links` row (`FOR UPDATE`), then
    the user's redemption row. Never commits. Raises `PrivateLinkInvalid` when the user has no
    redemption of the active link or the link is no longer valid or out of uses; the caller rolls
    back, so the use is not kept. At the last use the link becomes `expired` (`max_uses`).
    """

    def __init__(
        self,
        links_for: Callable[[AsyncSession], PrivateLinkRepository],
        events_for: Callable[[AsyncSession], EventReader],
        clock: Clock = utc_now,
    ) -> None:
        self._links_for = links_for
        self._events_for = events_for
        self._clock = clock

    async def record_join_use(self, session: AsyncSession, event_id: UUID, user_id: UUID) -> None:
        links = self._links_for(session)
        link = await links.get_active_by_event(event_id, for_update=True)
        if link is None:
            raise PrivateLinkInvalid
        counted = await links.is_use_counted(link.id, user_id)
        if counted is None:
            raise PrivateLinkInvalid
        if counted:
            return
        event = await self._events_for(session).get_event(event_id)
        now = self._clock()
        if event is None:
            raise PrivateLinkInvalid
        verdict = judge_link(
            status=link.status,
            expires_at=link.expires_at,
            max_uses=link.max_uses,
            uses_count=link.uses_count,
            event_start_at=event.start_at,
            event_state=event.state,
            now=now,
        )
        if verdict is not LinkVerdict.USABLE:
            raise PrivateLinkInvalid
        await links.count_use(link.id, user_id, now=now)
