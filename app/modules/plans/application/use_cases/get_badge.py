from collections.abc import Iterable, Mapping, Sequence
from uuid import UUID

from app.common.clock import Clock
from app.common.contracts.chat_unread import ChatState, ChatUnreadReader
from app.common.contracts.event_facts import EventFacts, EventReader
from app.common.contracts.event_membership import EventMembershipReader, UserEventRelation
from app.modules.plans.application.dto import PlanBadgeDto
from app.modules.plans.domain.entities import PlanItem
from app.modules.plans.domain.enums import PlanItemRole, PlanSection
from app.modules.plans.domain.interfaces.repositories import PlanItemRepository
from app.modules.plans.domain.rules.item_status import is_going, may_open_chat
from app.modules.plans.domain.rules.sections import section_of


class GetBadgeUseCase:
    """`plans_get_badge` (BRQ-08 R7, AC12; BRQ-09 R4, R8).

    The total unread over the caller's chat-eligible items, with the same rules as the chat entry
    of `plans_list_my_events` (`item_status.is_going`, `may_open_chat`; D-PLN-66), so the badge
    is the sum of the entries the list shows (D-PLN-70). One batch call per port, none when its
    list is empty: event states, live relations of upcoming participant items, then unread for
    the eligible events only, since `ChatUnreadReader` does not check membership (D-CHT-29).
    Read-only chats count 0; blocked authors are excluded by chats. The clock is read once.
    Read only.
    """

    def __init__(
        self,
        items: PlanItemRepository,
        events: EventReader,
        memberships: EventMembershipReader,
        chats: ChatUnreadReader,
        clock: Clock,
    ) -> None:
        self._items = items
        self._events = events
        self._memberships = memberships
        self._chats = chats
        self._clock = clock

    async def execute(self, user_id: UUID) -> PlanBadgeDto:
        items = await self._items.list_all_for_user(user_id)
        if not items:
            return PlanBadgeDto(unread_chat_messages=0)
        now = self._clock()
        sections = {
            item.id: section_of(
                now, start_at=item.start_at, end_at=item.end_at, cancelled_at=item.cancelled_at
            )
            for item in items
        }
        facts = await self._events.get_events(_unique(item.event_id for item in items))
        known = [item for item in items if item.event_id in facts]  # unknown: none (D-PLN-65)
        relations = await self._relations(
            user_id,
            _unique(
                item.event_id
                for item in known
                if item.role is PlanItemRole.PARTICIPANT
                and sections[item.id] is PlanSection.UPCOMING
            ),
        )
        eligible = _unique(
            item.event_id
            for item in known
            if _may_open_chat(item, sections[item.id], facts[item.event_id], relations)
        )
        if not eligible:
            return PlanBadgeDto(unread_chat_messages=0)
        unread = await self._chats.get_unread(user_id, eligible)
        return PlanBadgeDto(
            unread_chat_messages=sum(
                max(info.unread_count, 0)
                for info in unread.values()
                if info.state is ChatState.OPEN
            )
        )

    async def _relations(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, UserEventRelation]:
        if not event_ids:
            return {}
        return await self._memberships.get_user_relations(user_id, event_ids)


def _may_open_chat(
    item: PlanItem,
    section: PlanSection,
    facts: EventFacts,
    relations: Mapping[UUID, UserEventRelation],
) -> bool:
    relation = relations.get(item.event_id) if section is PlanSection.UPCOMING else None
    return may_open_chat(
        is_organizer=item.role is PlanItemRole.ORGANIZER,
        is_going=is_going(
            role=item.role,
            section=section,
            stored=item.relation,
            live=None if relation is None else relation.relation,
        ),
        state=facts.state,
    )


def _unique(event_ids: Iterable[UUID]) -> list[UUID]:
    return list(dict.fromkeys(event_ids))
