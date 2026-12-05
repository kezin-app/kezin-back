"""`GetBadgeUseCase` with full-Protocol doubles (BRQ-08 R7, AC12; BRQ-09 R4, R8; D-PLN-66,
D-PLN-70..73)."""

import asyncio
from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

from app.common.contracts.chat_unread import ChatState, ChatUnreadReader
from app.common.contracts.event_facts import EventFacts, EventReader
from app.common.contracts.event_membership import (
    EventMembershipReader,
    UserEventRelation,
    ViewerRelation,
)
from app.modules.plans.application.use_cases.get_badge import GetBadgeUseCase
from app.modules.plans.domain.enums import PlanItemRelation, PlanItemRole
from app.modules.plans.domain.interfaces.repositories import PlanItemRepository
from tests.plans.fakes import (
    NOW,
    FakeChatUnreadReader,
    FakeEventReader,
    FakeMembershipReader,
    InMemoryPlanItemRepository,
    make_event_facts,
    make_plan_item,
)

HOUR = timedelta(hours=1)
USER = uuid4()


class CountingEventReader(FakeEventReader):
    def __init__(self) -> None:
        super().__init__()
        self.event_calls: list[tuple[UUID, ...]] = []

    async def get_events(self, event_ids: Sequence[UUID]) -> Mapping[UUID, EventFacts]:
        self.event_calls.append(tuple(event_ids))
        return await super().get_events(event_ids)


class CountingMembershipReader(FakeMembershipReader):
    def __init__(self) -> None:
        super().__init__()
        self.relation_calls: list[tuple[UUID, ...]] = []
        self.only_known = False  # answer only the relations that were set

    async def get_user_relations(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, UserEventRelation]:
        self.relation_calls.append(tuple(event_ids))
        relations = await super().get_user_relations(user_id, event_ids)
        if self.only_known:
            return {i: r for i, r in relations.items() if (i, user_id) in self.relations}
        return relations


class World:
    def __init__(self) -> None:
        self.items = InMemoryPlanItemRepository()
        self.events = CountingEventReader()
        self.memberships = CountingMembershipReader()
        self.chats = FakeChatUnreadReader()

    def event(
        self,
        *,
        unread: int | None = 0,
        chat_state: ChatState = ChatState.OPEN,
        role: PlanItemRole = PlanItemRole.PARTICIPANT,
        relation: PlanItemRelation = PlanItemRelation.GOING,
        live: ViewerRelation | None = ViewerRelation.GOING,
        start_in: timedelta = 48 * HOUR,
        state: Any = "published",
        known: bool = True,
        user_id: UUID = USER,
    ) -> UUID:
        """One event of the caller with its item, its live relation and, unless `unread` is
        None, its chat."""
        facts = make_event_facts(state=state, start_at=NOW + start_in)
        if known:
            self.events.add(facts)
        if role is PlanItemRole.ORGANIZER:
            relation = PlanItemRelation.ORGANIZING
        item = make_plan_item(
            user_id=user_id,
            event_id=facts.event_id,
            role=role,
            relation=relation,
            start_at=facts.start_at,
        )
        self.items.rows[(item.user_id, item.event_id, item.role)] = item
        if live is not None and role is PlanItemRole.PARTICIPANT:
            self.memberships.set_relation(facts.event_id, user_id, live)
        if unread is not None:
            self.chats.add(facts.event_id, unread=unread, state=chat_state)
        return facts.event_id

    def badge(self) -> int:
        items: PlanItemRepository = self.items
        events: EventReader = self.events
        memberships: EventMembershipReader = self.memberships
        chats: ChatUnreadReader = self.chats
        use_case = GetBadgeUseCase(items, events, memberships, chats, lambda: NOW)
        return asyncio.run(use_case.execute(USER)).unread_chat_messages


def test_the_badge_sums_unread_over_the_chat_eligible_events() -> None:
    world = World()
    going = world.event(unread=3)
    organized = world.event(unread=4, role=PlanItemRole.ORGANIZER)
    past_going = world.event(unread=2, start_in=-48 * HOUR, live=None)
    completed = world.event(unread=1, start_in=-48 * HOUR, live=None, state="completed")
    cancelled = world.event(unread=5, state="cancelled")
    waitlisted = world.event(
        unread=7, relation=PlanItemRelation.WAITLISTED, live=ViewerRelation.WAITLISTED
    )
    pending = world.event(unread=7, relation=PlanItemRelation.PENDING, live=ViewerRelation.PENDING)
    left = world.event(unread=7, live=ViewerRelation.NONE)  # projection not applied yet
    past_waitlisted = world.event(
        unread=7, relation=PlanItemRelation.WAITLISTED, start_in=-48 * HOUR, live=None
    )
    hidden = world.event(unread=7, state="hidden")
    under_review = world.event(unread=7, role=PlanItemRole.ORGANIZER, state="under_review")
    read_only = world.event(unread=9, chat_state=ChatState.READ_ONLY)
    world.event(unread=None)  # no chat
    world.event(unread=7, known=False)  # events does not know it (D-PLN-65)
    world.event(unread=7, user_id=uuid4())  # another user's item

    assert world.badge() == 3 + 4 + 2 + 1 + 5

    assert len(world.chats.calls) == 1
    asked = set(world.chats.calls[0])
    assert {going, organized, past_going, completed, cancelled, read_only} <= asked
    for event_id in (waitlisted, pending, left, past_waitlisted, hidden, under_review):
        assert event_id not in asked  # the chats port does not check membership (D-CHT-29)


def test_one_call_per_port_and_relations_only_for_upcoming_participant_items() -> None:
    world = World()
    upcoming = world.event(unread=1)
    world.event(unread=1, start_in=-48 * HOUR, live=None)
    world.event(unread=1, role=PlanItemRole.ORGANIZER)

    assert world.badge() == 3

    assert len(world.events.event_calls) == 1
    assert len(set(world.events.event_calls[0])) == 3
    assert world.memberships.relation_calls == [(upcoming,)]
    assert len(world.chats.calls) == 1


def test_no_relation_call_without_upcoming_participant_items() -> None:
    world = World()
    world.event(unread=2, role=PlanItemRole.ORGANIZER)

    assert world.badge() == 2
    assert world.memberships.relation_calls == []


def test_no_port_call_without_items() -> None:
    world = World()

    assert world.badge() == 0
    assert world.events.event_calls == []
    assert world.memberships.relation_calls == []
    assert world.chats.calls == []


def test_no_chat_call_without_eligible_items() -> None:
    world = World()
    world.event(unread=4, relation=PlanItemRelation.WAITLISTED, live=ViewerRelation.WAITLISTED)

    assert world.badge() == 0
    assert world.chats.calls == []


def test_a_missing_relation_falls_back_to_the_stored_one() -> None:
    world = World()
    world.memberships.only_known = True
    world.event(unread=6, live=None)  # the reader has no answer: stored going (D-PLN-62)
    world.event(unread=8, relation=PlanItemRelation.PENDING, live=None)

    assert world.badge() == 6
