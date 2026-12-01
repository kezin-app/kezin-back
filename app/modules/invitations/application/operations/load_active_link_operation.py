from datetime import datetime

from app.common.contracts.event_facts import EventFacts
from app.modules.invitations.domain.entities import PrivateLink
from app.modules.invitations.domain.enums import PrivateLinkStatus
from app.modules.invitations.domain.exceptions import PrivateLinkNotFoundError
from app.modules.invitations.domain.interfaces.repositories import PrivateLinkRepository, UnitOfWork
from app.modules.invitations.domain.rules.private_link_validity import LinkVerdict, judge_link


async def load_active_link(
    links: PrivateLinkRepository,
    unit_of_work: UnitOfWork,
    event: EventFacts,
    now: datetime,
) -> PrivateLink:
    """The event's active link, locked; a link that ran out of time or uses is moved to `expired`
    on the way (lazy expiry) and then counts as absent (PRIVATE_LINK_NOT_FOUND)."""
    link = await links.get_active_by_event(event.event_id, for_update=True)
    if link is None:
        raise PrivateLinkNotFoundError
    verdict = judge_link(
        status=link.status,
        expires_at=link.expires_at,
        max_uses=link.max_uses,
        uses_count=link.uses_count,
        event_start_at=event.start_at,
        event_state=event.state,
        now=now,
    )
    if verdict.expired_reason is not None:
        await links.end(
            link.id,
            status=PrivateLinkStatus.EXPIRED,
            ended_at=now,
            expired_reason=verdict.expired_reason,
        )
        await unit_of_work.commit()
        raise PrivateLinkNotFoundError
    if verdict is LinkVerdict.INACTIVE:
        raise PrivateLinkNotFoundError
    return link
