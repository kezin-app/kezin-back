"""`ListMyEventsUseCase` with full-Protocol doubles (BRQ-08 S1 steps 1-3, A2, A3, A10, R1, R2,
R5, AC1, AC2, AC3, AC10, AC12, AC13; Q-PLANS-1, Q-PLANS-2; D-18; D-PLN-1, D-PLN-40..47)."""

import asyncio
from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.contracts.attendance_records import (
    AttendanceRecordReader,
    RecordingStatus,
)
from app.common.contracts.chat_unread import ChatState, ChatUnreadReader
from app.common.contracts.event_facts import (
    EventFacts,
    EventReader,
    EventRefValue,
    EventViewerSummary,
)
from app.common.contracts.event_membership import (
    ConfirmationState,
    EventMembershipReader,
    UserEventRelation,
    ViewerRelation,
)
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import SortingMethod
from app.modules.plans.application.dto import MyEventsQuery, PlanItemDto, PlanItemPageDto
from app.modules.plans.application.use_cases.list_my_events import ListMyEventsUseCase
from app.modules.plans.domain.enums import (
    PlanItemRelation,
    PlanItemRole,
    PlanNextAction,
    PlanOrganizerCheckOff,
    PlanParticipationStatus,
    PlanSection,
)
from app.modules.plans.domain.interfaces.repositories import PlanItemRepository
from tests.plans.fakes import (
    NOW,
    FakeAttendanceRecordReader,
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
        self.summary_calls: list[tuple[tuple[UUID, ...], UUID, str]] = []

    async def get_viewer_summaries(
        self, event_ids: Sequence[UUID], viewer_id: UUID, language: str
    ) -> Mapping[UUID, EventViewerSummary]:
        self.summary_calls.append((tuple(event_ids), viewer_id, language))
        return await super().get_viewer_summaries(event_ids, viewer_id, language)


class CountingMembershipReader(FakeMembershipReader):
    def __init__(self) -> None:
        super().__init__()
        self.relation_calls: list[tuple[UUID, ...]] = []

    async def get_user_relations(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, UserEventRelation]:
        self.relation_calls.append(tuple(event_ids))
        return await super().get_user_relations(user_id, event_ids)


class World:
    def __init__(self) -> None:
        self.items = InMemoryPlanItemRepository()
        self.events = CountingEventReader()
        self.memberships = CountingMembershipReader()
        self.attendance = FakeAttendanceRecordReader()
        self.chats = FakeChatUnreadReader()

    def event(
        self,
        *,
        role: PlanItemRole = PlanItemRole.PARTICIPANT,
        relation: PlanItemRelation = PlanItemRelation.GOING,
        live: ViewerRelation | None = ViewerRelation.GOING,
        confirmation: ConfirmationState | None = ConfirmationState.CONFIRMED,
        position: int | None = None,
        start_in: timedelta = 48 * HOUR,
        state: Any = "published",
        cancelled: bool = False,
        place_text: str | None = "Abay avenue 1",
        reason: str | None = None,
    ) -> EventFacts:
        facts = make_event_facts(state=state, start_at=NOW + start_in)
        self.events.add(facts)
        self.events.summaries[facts.event_id] = EventViewerSummary(
            ref=EventRefValue(
                event_id=facts.event_id,
                title=facts.title,
                type=facts.type,
                state=facts.state,
                start_at=facts.start_at,
                end_at=facts.end_at,
            ),
            cover=None,
            place_text=place_text,
            cancellation_reason=reason,
        )
        if role is PlanItemRole.ORGANIZER:
            relation = PlanItemRelation.ORGANIZING
        item = make_plan_item(
            user_id=USER,
            event_id=facts.event_id,
            role=role,
            relation=relation,
            start_at=facts.start_at,
            cancelled_at=NOW - 72 * HOUR if cancelled else None,
        )
        self.items.rows[(USER, facts.event_id, role)] = item
        if role is PlanItemRole.PARTICIPANT and live is not None:
            self.memberships.relations[(facts.event_id, USER)] = UserEventRelation(
                event_id=facts.event_id,
                relation=live,
                participation_id=None,
                waitlist_position=position,
                confirmation=confirmation,
            )
        return facts

    def use_case(self) -> ListMyEventsUseCase:
        return ListMyEventsUseCase(
            self.items, self.events, self.memberships, self.attendance, self.chats, lambda: NOW
        )

    def list(
        self,
        section: PlanSection = PlanSection.UPCOMING,
        *,
        sort_key: str = "start_at",
        sorting_method: SortingMethod | None = None,
        limit: int = 20,
        page_number: int = 1,
    ) -> PlanItemPageDto:
        query = MyEventsQuery(
            section=section,
            page_number=page_number,
            limit=limit,
            sort_key=sort_key,
            sorting_method=sorting_method,
        )
        return asyncio.run(self.use_case().execute(USER, query, "kk"))


def _one(page: PlanItemPageDto) -> PlanItemDto:
    assert len(page.items) == 1
    return page.items[0]


def test_the_doubles_implement_the_full_protocols() -> None:
    world = World()
    repository: PlanItemRepository = world.items
    events: EventReader = world.events
    memberships: EventMembershipReader = world.memberships
    attendance: AttendanceRecordReader = world.attendance
    chats: ChatUnreadReader = world.chats
    assert all((repository, events, memberships, attendance, chats))


def test_going_item_in_the_confirmation_window_offers_confirm_and_the_chat() -> None:
    world = World()
    facts = world.event(start_in=10 * HOUR, confirmation=ConfirmationState.NONE)
    chat = world.chats.add(facts.event_id, unread=4)

    item = _one(world.list())

    assert item.role is PlanItemRole.PARTICIPANT
    assert item.participation_status is PlanParticipationStatus.GOING
    assert item.next_action is PlanNextAction.CONFIRM_ATTENDANCE
    assert item.chat is not None
    assert (item.chat.chat_id, item.chat.unread_count, item.chat.read_only) == (
        chat.chat_id,
        4,
        False,
    )
    assert item.place_name == "Abay avenue 1"
    assert item.organizer_check_off is None
    assert item.waitlist_position is None


def test_a_confirmation_read_live_removes_the_confirm_action() -> None:
    world = World()
    world.event(start_in=10 * HOUR, confirmation=ConfirmationState.CONFIRMED)

    assert _one(world.list()).next_action is PlanNextAction.NONE


def test_waitlisted_item_has_its_position_and_no_chat() -> None:
    world = World()
    facts = world.event(
        relation=PlanItemRelation.WAITLISTED, live=ViewerRelation.WAITLISTED, position=3
    )
    world.chats.add(facts.event_id, unread=2)

    item = _one(world.list())

    assert item.participation_status is PlanParticipationStatus.WAITLISTED
    assert item.waitlist_position == 3
    assert item.chat is None
    assert item.next_action is PlanNextAction.NONE
    assert world.chats.calls == []


def test_pending_item_has_no_chat() -> None:
    world = World()
    world.event(relation=PlanItemRelation.PENDING, live=ViewerRelation.PENDING)

    item = _one(world.list())

    assert item.participation_status is PlanParticipationStatus.PENDING
    assert item.chat is None


def test_organizer_item_in_progress_offers_check_off() -> None:
    world = World()
    facts = world.event(role=PlanItemRole.ORGANIZER, start_in=-HOUR)
    world.chats.add(facts.event_id, unread=1)

    item = _one(world.list())

    assert item.role is PlanItemRole.ORGANIZER
    assert item.participation_status is None
    assert item.organizer_check_off is None
    assert item.next_action is PlanNextAction.CHECK_OFF
    assert item.chat is not None
    assert world.memberships.relation_calls == []


def test_organizer_item_under_review_has_no_chat_and_no_action() -> None:
    world = World()
    world.event(role=PlanItemRole.ORGANIZER, state="under_review", start_in=HOUR / 2)

    item = _one(world.list())

    assert item.next_action is PlanNextAction.NONE
    assert item.chat is None
    assert item.event.state == "under_review"


def test_cancelled_before_start_stays_upcoming_with_the_reason() -> None:
    world = World()
    facts = world.event(state="cancelled", cancelled=True, reason="Organizer is ill")
    world.chats.add(facts.event_id, state=ChatState.READ_ONLY)

    item = _one(world.list())

    assert item.cancellation_reason == "Organizer is ill"
    assert item.next_action is PlanNextAction.NONE
    assert item.chat is not None
    assert (item.chat.read_only, item.chat.unread_count) == (True, None)
    assert world.list(PlanSection.PAST).items == ()


def test_cancelled_event_moves_to_past_at_start() -> None:
    world = World()
    world.event(state="cancelled", cancelled=True, start_in=-HOUR)

    assert world.list().items == ()
    item = _one(world.list(PlanSection.PAST))
    assert item.participation_status is PlanParticipationStatus.UNRECORDED


@pytest.mark.parametrize(
    ("recording", "record", "expected"),
    [
        (RecordingStatus.RECORDED, True, PlanParticipationStatus.ATTENDED),
        (RecordingStatus.RECORDED, False, PlanParticipationStatus.MISSED),
        (RecordingStatus.PENDING, False, PlanParticipationStatus.UNRECORDED),
        (RecordingStatus.NOT_RECORDED, False, PlanParticipationStatus.UNRECORDED),
    ],
)
def test_past_participant_status(
    recording: RecordingStatus, record: bool, expected: PlanParticipationStatus
) -> None:
    world = World()
    facts = world.event(start_in=-72 * HOUR, state="completed")
    world.attendance.statuses[facts.event_id] = recording
    if record:
        world.attendance.records.add((USER, facts.event_id))

    item = _one(world.list(PlanSection.PAST))

    assert item.participation_status is expected
    assert item.organizer_check_off is None


@pytest.mark.parametrize(
    ("recording", "expected"),
    [
        (RecordingStatus.PENDING, PlanOrganizerCheckOff.CHECK_OFF_OPEN),
        (RecordingStatus.RECORDED, PlanOrganizerCheckOff.RECORDED),
        (RecordingStatus.NOT_RECORDED, PlanOrganizerCheckOff.NOT_RECORDED),
    ],
)
def test_past_organizer_item_check_off_and_never_attended(
    recording: RecordingStatus, expected: PlanOrganizerCheckOff
) -> None:
    world = World()
    facts = world.event(role=PlanItemRole.ORGANIZER, start_in=-72 * HOUR, state="completed")
    world.attendance.statuses[facts.event_id] = recording
    world.attendance.records.add((USER, facts.event_id))  # an author record is never "attended"

    item = _one(world.list(PlanSection.PAST))

    assert item.organizer_check_off is expected
    assert item.participation_status is None


def test_past_organizer_item_inside_the_check_off_window_offers_check_off() -> None:
    world = World()
    world.event(role=PlanItemRole.ORGANIZER, start_in=-4 * HOUR)

    item = _one(world.list(PlanSection.PAST))

    assert item.organizer_check_off is PlanOrganizerCheckOff.CHECK_OFF_OPEN
    assert item.next_action is PlanNextAction.CHECK_OFF


def test_waitlisted_and_pending_items_are_not_listed_in_past() -> None:
    world = World()
    world.event(
        relation=PlanItemRelation.WAITLISTED, live=ViewerRelation.WAITLISTED, start_in=-5 * HOUR
    )
    world.event(relation=PlanItemRelation.PENDING, live=ViewerRelation.PENDING, start_in=-5 * HOUR)

    page = world.list(PlanSection.PAST)

    assert page.items == ()
    assert page.pagination.total_items == 0


def test_private_place_is_absent_when_the_reader_hides_it() -> None:
    world = World()
    world.event(place_text=None)

    assert _one(world.list()).place_name is None


def test_empty_page_calls_no_port() -> None:
    world = World()

    page = world.list()

    assert page.items == ()
    assert page.pagination.total_items == 0
    assert world.events.summary_calls == []
    assert world.memberships.relation_calls == []
    assert world.attendance.calls == []
    assert world.chats.calls == []


def test_other_sort_key_is_rejected() -> None:
    world = World()
    world.event()

    with pytest.raises(InvalidSortKeyError):
        world.list(sort_key="created_at")


def test_each_port_is_called_once_per_page_with_the_page_events() -> None:
    world = World()
    going = world.event(start_in=-HOUR)
    organizer = world.event(role=PlanItemRole.ORGANIZER, start_in=2 * HOUR)
    waitlisted = world.event(
        relation=PlanItemRelation.WAITLISTED, live=ViewerRelation.WAITLISTED, position=1
    )
    for facts in (going, organizer, waitlisted):
        world.chats.add(facts.event_id)

    page = world.list()

    assert len(page.items) == 3
    assert len(world.events.summary_calls) == 1
    assert world.events.summary_calls[0][1:] == (USER, "kk")
    assert world.memberships.relation_calls == [(going.event_id, waitlisted.event_id)]
    assert world.attendance.calls == [("get_user_records", (going.event_id,))]
    assert world.chats.calls == [(going.event_id, organizer.event_id)]


def test_past_page_reads_records_and_recording_statuses_once() -> None:
    world = World()
    first = world.event(start_in=-72 * HOUR, state="completed")
    second = world.event(role=PlanItemRole.ORGANIZER, start_in=-96 * HOUR, state="completed")

    world.list(PlanSection.PAST)

    assert world.attendance.calls == [
        ("get_user_records", (first.event_id,)),
        ("get_recording_statuses", (first.event_id, second.event_id)),
    ]


def test_upcoming_ascends_and_past_descends_by_default_and_sorting_method_wins() -> None:
    world = World()
    later = world.event(start_in=72 * HOUR)
    sooner = world.event(start_in=24 * HOUR)
    old = world.event(start_in=-96 * HOUR, state="completed")
    older = world.event(start_in=-120 * HOUR, state="completed")

    def ids(page: PlanItemPageDto) -> list[UUID]:
        return [item.event.event_id for item in page.items]

    assert ids(world.list()) == [sooner.event_id, later.event_id]
    assert ids(world.list(sorting_method=SortingMethod.DESC)) == [
        later.event_id,
        sooner.event_id,
    ]
    assert ids(world.list(PlanSection.PAST)) == [old.event_id, older.event_id]
    assert ids(world.list(PlanSection.PAST, sorting_method=SortingMethod.ASC)) == [
        older.event_id,
        old.event_id,
    ]


def test_paging_reports_the_section_total() -> None:
    world = World()
    for hours in (24, 48, 72):
        world.event(start_in=hours * HOUR)

    page = world.list(limit=2, page_number=2)

    assert len(page.items) == 1
    assert (page.pagination.total_items, page.pagination.total_pages) == (3, 2)
    assert page.pagination.has_previous and not page.pagination.has_next


def test_an_event_the_reader_no_longer_returns_is_left_out() -> None:
    world = World()
    facts = world.event()
    del world.events.summaries[facts.event_id]

    page = world.list()

    assert page.items == ()
    assert world.memberships.relation_calls == []


def test_a_live_none_keeps_the_stored_status_but_opens_no_chat_and_no_action() -> None:
    world = World()
    facts = world.event(live=None, start_in=HOUR / 2)  # participations reports `none`
    world.chats.add(facts.event_id, unread=1)

    item = _one(world.list())

    assert item.participation_status is PlanParticipationStatus.GOING
    assert item.next_action is PlanNextAction.NONE
    assert item.chat is None
    assert world.chats.calls == []
    assert world.attendance.calls == []


class OmittingMembershipReader(CountingMembershipReader):
    async def get_user_relations(
        self, user_id: UUID, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, UserEventRelation]:
        await super().get_user_relations(user_id, event_ids)
        return {}


def test_a_relation_missing_from_the_reader_falls_back_to_the_stored_one() -> None:
    world = World()
    world.memberships = OmittingMembershipReader()
    world.event(start_in=HOUR / 2)

    item = _one(world.list())

    assert item.participation_status is PlanParticipationStatus.GOING
    assert item.next_action is PlanNextAction.SCAN_QR


def test_a_promotion_read_live_makes_the_waitlisted_item_going() -> None:
    world = World()
    facts = world.event(relation=PlanItemRelation.WAITLISTED, live=ViewerRelation.GOING)
    world.chats.add(facts.event_id, unread=2)

    item = _one(world.list())

    assert item.participation_status is PlanParticipationStatus.GOING
    assert item.waitlist_position is None
    assert item.chat is not None
    assert world.attendance.calls == [("get_user_records", (facts.event_id,))]


def test_a_live_waitlist_entry_shows_its_live_position() -> None:
    world = World()
    world.event(relation=PlanItemRelation.GOING, live=ViewerRelation.WAITLISTED, position=2)

    item = _one(world.list())

    assert (item.participation_status, item.waitlist_position) == (
        PlanParticipationStatus.WAITLISTED,
        2,
    )


def test_a_waitlist_position_below_one_is_not_shown() -> None:
    world = World()
    world.event(relation=PlanItemRelation.WAITLISTED, live=ViewerRelation.WAITLISTED, position=0)

    assert _one(world.list()).waitlist_position is None


def test_organizer_item_before_start_offers_show_qr() -> None:
    world = World()
    world.event(role=PlanItemRole.ORGANIZER, start_in=HOUR / 2)

    assert _one(world.list()).next_action is PlanNextAction.SHOW_QR
