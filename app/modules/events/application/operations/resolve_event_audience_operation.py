from uuid import UUID

from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_join_rights import EventJoinRightReader
from app.common.contracts.event_membership import EventMembershipReader, ViewerRelation
from app.modules.events.application.dto import ResolvedEventDto
from app.modules.events.domain.enums import EventAudience, EventType
from app.modules.events.domain.exceptions import EventNotFoundError
from app.modules.events.domain.interfaces.repositories import EventRepository
from app.modules.events.domain.rules.event_audience import decide_audience, is_visible_to_non_author


async def resolve_event_audience(
    *,
    events: EventRepository,
    membership: EventMembershipReader,
    blocks: BlockReader,
    join_rights: EventJoinRightReader,
    event_id: UUID,
    viewer_id: UUID | None,
) -> ResolvedEventDto:
    """Load an event and decide which page the viewer gets, or refuse with EVENT_NOT_FOUND.

    The refusal is the same for an unknown or deleted event, a frozen event, a Private Event
    the viewer has no tie to, and an event whose organizer blocked the viewer (BRQ-12 A3, AC4;
    BRQ-11 R6). A viewer who blocked the organizer still sees the event.
    """
    event = await events.get_event(event_id)
    if event is None:
        raise EventNotFoundError()
    if viewer_id == event.organizer_id:
        return ResolvedEventDto(event=event, audience=EventAudience.ORGANIZER, relation=None)
    if not is_visible_to_non_author(event.state):
        raise EventNotFoundError()
    relation = None
    has_join_right = False
    if viewer_id is not None:
        if await blocks.has_blocked(event.organizer_id, viewer_id):
            raise EventNotFoundError()
        relation = (await membership.get_user_relations(viewer_id, [event.id])).get(event.id)
        relation_kind = relation.relation if relation is not None else ViewerRelation.NONE
        if event.type is EventType.PRIVATE and relation_kind is ViewerRelation.NONE:
            has_join_right = (await join_rights.get_join_right(event.id, viewer_id)).granted
    else:
        relation_kind = ViewerRelation.NONE
    audience = decide_audience(
        event_type=event.type,
        is_signed_in=viewer_id is not None,
        is_going=relation_kind is ViewerRelation.GOING,
        has_open_request=relation_kind in (ViewerRelation.PENDING, ViewerRelation.WAITLISTED),
        has_join_right=has_join_right,
    )
    if audience is None:
        raise EventNotFoundError()
    return ResolvedEventDto(event=event, audience=audience, relation=relation)
