from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventFacts, EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.localization.service import translate
from app.modules.invitations.application.dto import SharePayloadDto
from app.modules.invitations.application.operations.load_shareable_event_operation import (
    load_shareable_event,
)
from app.modules.invitations.domain.interfaces.integrations import PrivateLinkTokenCodec
from app.modules.invitations.domain.interfaces.repositories import PrivateLinkRepository
from app.modules.invitations.domain.rules.almaty_time import ALMATY
from app.modules.invitations.domain.rules.private_link_validity import LinkVerdict, judge_link
from app.modules.invitations.domain.rules.share_links import private_link_url, public_event_url

MAX_SUBJECT = 80


class GetSharePayloadUseCase:
    """`invitations_get_share_payload` (BRQ-07 S1, S2, A1, A2, R1, R2, R4, AC1, AC2).

    A Public Event shares the public link (the event id) with its address. A Private Event shares
    its current private link and never the Event Location or Meeting Point; without an active
    valid link `has_link` is false and the text is empty. The text is in the request language.
    """

    def __init__(
        self,
        events: EventReader,
        membership: EventMembershipReader,
        links: PrivateLinkRepository,
        codec: PrivateLinkTokenCodec,
        clock: Clock = utc_now,
    ) -> None:
        self._events = events
        self._membership = membership
        self._links = links
        self._codec = codec
        self._clock = clock

    async def execute(self, event_id: UUID, user_id: UUID) -> SharePayloadDto:
        event = await load_shareable_event(self._events, self._membership, event_id, user_id)
        subject = event.title[:MAX_SUBJECT]
        if event.type == "public":
            url = public_event_url(event.event_id)
            return SharePayloadDto(
                event_id=event.event_id,
                link_kind="public",
                has_link=True,
                url=url,
                subject=subject,
                text=translate("share_text_public").format(
                    title=event.title,
                    when=_when(event),
                    address=event.location_text,
                    url=url,
                ),
                can_manage_link=False,
            )
        can_manage = event.organizer_id == user_id
        private_url = await self._private_url(event)
        return SharePayloadDto(
            event_id=event.event_id,
            link_kind="private",
            has_link=private_url is not None,
            url=private_url,
            subject=subject,
            text=""
            if private_url is None
            else translate("share_text_private").format(
                title=event.title, when=_when(event), url=private_url
            ),
            can_manage_link=can_manage,
        )

    async def _private_url(self, event: EventFacts) -> str | None:
        link = await self._links.get_active_by_event(event.event_id)
        if link is None:
            return None
        verdict = judge_link(
            status=link.status,
            expires_at=link.expires_at,
            max_uses=link.max_uses,
            uses_count=link.uses_count,
            event_start_at=event.start_at,
            event_state=event.state,
            now=self._clock(),
        )
        if verdict is not LinkVerdict.USABLE:
            return None
        return private_link_url(self._codec.encode(link.id))


def _when(event: EventFacts) -> str:
    return event.start_at.astimezone(ALMATY).strftime("%d.%m.%Y %H:%M")
