from dataclasses import dataclass
from datetime import datetime

from app.common.contracts.event_facts import EventFacts, EventReader
from app.modules.invitations.domain.entities import PrivateLink
from app.modules.invitations.domain.enums import ExpiredReason, PrivateLinkStatus
from app.modules.invitations.domain.exceptions import PrivateLinkInvalidError
from app.modules.invitations.domain.interfaces.integrations import PrivateLinkTokenCodec
from app.modules.invitations.domain.interfaces.repositories import PrivateLinkRepository, UnitOfWork
from app.modules.invitations.domain.rules.private_link_validity import (
    LinkVerdict,
    is_cancelled_variant,
    judge_link,
)


@dataclass(frozen=True, slots=True)
class ResolvedLink:
    link: PrivateLink
    event: EventFacts
    cancelled: bool


async def resolve_private_link(
    *,
    token: str,
    codec: PrivateLinkTokenCodec,
    links: PrivateLinkRepository,
    events: EventReader,
    unit_of_work: UnitOfWork,
    now: datetime,
) -> ResolvedLink:
    """Token to a usable link and its live event, or the cancelled variant, or
    PRIVATE_LINK_INVALID for every other case (BRQ-07 A3, AC5, AC6, AC15; BRQ-12 A9, A11).

    Order: decode the token, load the link, return the cancelled variant for a link that was
    active when its event was cancelled, then apply the validity rule. A preview or redeem never
    changes a link except lazy expiry (written and committed before the refusal).
    """
    link_id = codec.decode(token)
    link = None if link_id is None else await links.get(link_id)
    event = None if link is None else await events.get_event(link.event_id)
    if link is None or event is None:
        raise PrivateLinkInvalidError
    if is_cancelled_variant(link.status, link.expired_reason):
        return ResolvedLink(link, event, cancelled=True)
    if link.status is PrivateLinkStatus.ACTIVE and event.state == "cancelled":
        await links.end(
            link.id,
            status=PrivateLinkStatus.EXPIRED,
            ended_at=now,
            expired_reason=ExpiredReason.EVENT_CANCELLED,
        )
        await unit_of_work.commit()
        return ResolvedLink(link, event, cancelled=True)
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
        return ResolvedLink(link, event, cancelled=False)
    if verdict.expired_reason is not None:
        await links.end(
            link.id,
            status=PrivateLinkStatus.EXPIRED,
            ended_at=now,
            expired_reason=verdict.expired_reason,
        )
        await unit_of_work.commit()
    raise PrivateLinkInvalidError
