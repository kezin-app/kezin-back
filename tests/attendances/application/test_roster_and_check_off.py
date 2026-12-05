"""CAP-6 «Кто был» with doubles: `attendances_list_roster` and `attendances_submit_check_off`
(BRQ-06 S2 steps 1-2, S3 step 1, A3, A7, R3, R4, R11, AC3, AC5, AC6, AC7, AC13, AC14). The SQL,
the transaction and the API run against PostgreSQL in
`tests/attendances/integration/test_roster_and_check_off_integration.py`."""

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.exceptions.base import ApplicationError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.modules.attendances.application.dto import CheckOffCommand
from app.modules.attendances.application.use_cases.list_roster import ListRosterUseCase
from app.modules.attendances.application.use_cases.submit_check_off import SubmitCheckOffUseCase
from app.modules.attendances.domain.enums import (
    AttendanceMethod,
    CorrectionAction,
    CorrectionActorKind,
)
from app.modules.attendances.domain.events import RECORD_CREATED, RECORD_REMOVED
from app.modules.attendances.domain.rules.removal_actor import removal_event_actor_kind
from tests.attendances.fakes import (
    FakeEventReader,
    FakeMembershipReader,
    FakePersonReader,
    InMemoryEventStateRepository,
    InMemoryRecordRepository,
    RecordingOutbox,
    make_event_facts,
    make_record,
)

START = datetime(2027, 3, 1, 15, 0, tzinfo=UTC)
END = START + timedelta(hours=2)
QR = AttendanceMethod.QR
CHECKOFF = AttendanceMethod.CHECKOFF


class CountingUnitOfWork:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        raise AssertionError("the use case never rolls back itself")


class World:
    def __init__(self, now: datetime = START + timedelta(minutes=30)) -> None:
        self.now = now
        self.organizer = uuid4()
        self.event = make_event_facts(organizer_id=self.organizer, start_at=START)
        self.events = FakeEventReader(self.event)
        self.states = InMemoryEventStateRepository()
        self.records = InMemoryRecordRepository()
        self.memberships = FakeMembershipReader()
        self.people = FakePersonReader()
        self.outbox = RecordingOutbox()
        self.unit_of_work = CountingUnitOfWork()
        self.people.name(self.organizer, "Zarina")
        asyncio.run(
            self.states.insert_if_absent(
                event_id=self.event.event_id,
                organizer_id=self.organizer,
                start_at=START,
                end_at=END,
                now=START - timedelta(days=1),
            )
        )

    @property
    def event_id(self) -> UUID:
        return self.event.event_id

    def going(self, name: str) -> UUID:
        user_id = self.people.name(uuid4(), name)
        self.memberships.join(self.event_id, user_id)
        return user_id

    def record(self, user_id: UUID, *methods: AttendanceMethod, author: bool = False) -> None:
        self.records.add(
            make_record(
                event_id=self.event_id,
                user_id=user_id,
                methods=frozenset(methods),
                is_author=author,
            )
        )

    def roster(
        self,
        *,
        user_id: UUID | None = None,
        page: int = 1,
        limit: int = 20,
        sort_key: str = "display_name",
        sorting_method: SortingMethod = SortingMethod.ASC,
    ) -> Any:
        use_case = ListRosterUseCase(
            self.states,
            self.records,
            self.events,
            self.memberships,
            self.people,
            clock=lambda: self.now,
        )
        request = BaseListRequest(
            page_number=page, limit=limit, sorting_method=sorting_method, sort_key=sort_key
        )
        return asyncio.run(use_case.execute(user_id or self.organizer, self.event_id, request))

    def check_off(
        self,
        mark: Sequence[UUID] = (),
        unmark: Sequence[UUID] = (),
        *,
        confirm: bool = False,
        user_id: UUID | None = None,
    ) -> Any:
        use_case = SubmitCheckOffUseCase(
            self.states,
            self.records,
            self.events,
            self.memberships,
            self.outbox,
            self.unit_of_work,
            clock=lambda: self.now,
        )
        command = CheckOffCommand(
            mark_user_ids=tuple(mark), unmark_user_ids=tuple(unmark), confirm_qr_removal=confirm
        )
        return asyncio.run(use_case.execute(user_id or self.organizer, self.event_id, command))

    def active_methods(self, user_id: UUID) -> frozenset[AttendanceMethod] | None:
        record = asyncio.run(self.records.get_active(self.event_id, user_id))
        return None if record is None else record.methods


def _code(call: Any) -> str:
    with pytest.raises(ApplicationError) as raised:
        call()
    return raised.value.code


# --- roster -------------------------------------------------------------------------------


def test_the_organizer_row_comes_first_ticked_and_locked_then_going_by_display_name() -> None:
    world = World()
    world.record(world.organizer, AttendanceMethod.AUTHOR, author=True)
    bolat = world.going("bolat")
    aru = world.going("Aru")
    world.record(bolat, QR)

    page = world.roster()

    organizer, first, second = page.items
    assert (organizer.person.user_id, organizer.is_organizer, organizer.attended) == (
        world.organizer,
        True,
        True,
    )
    assert (organizer.locked, organizer.editable, organizer.methods) == (
        True,
        False,
        frozenset({AttendanceMethod.AUTHOR}),
    )
    assert [first.person.user_id, second.person.user_id] == [aru, bolat]
    assert (first.attended, first.methods, first.locked, first.editable) == (
        False,
        frozenset(),
        False,
        True,
    )
    assert (second.attended, second.methods) == (True, frozenset({QR}))
    assert page.pagination.total_items == 3


def test_the_organizer_row_is_ticked_before_the_author_job_ran() -> None:
    world = World()

    [organizer] = world.roster().items

    assert (organizer.attended, organizer.methods, organizer.locked) == (True, frozenset(), True)


def test_waitlisted_pending_and_withdrawn_users_are_not_listed() -> None:
    world = World()
    going = world.going("Aru")
    withdrawn = world.people.name(uuid4(), "Dana")
    world.record(withdrawn, QR)  # scanned, then left: has a record, not going any more

    ids = [item.person.user_id for item in world.roster().items]

    assert ids == [world.organizer, going]


def test_descending_order_keeps_the_organizer_first_and_pages_follow() -> None:
    world = World()
    names = ["Aru", "Bolat", "Dana"]
    ids = [world.going(name) for name in names]

    page_one = world.roster(sorting_method=SortingMethod.DESC, limit=2)
    page_two = world.roster(sorting_method=SortingMethod.DESC, limit=2, page=2)

    assert [item.person.user_id for item in page_one.items] == [world.organizer, ids[2]]
    assert [item.person.user_id for item in page_two.items] == [ids[1], ids[0]]
    assert (page_one.pagination.total_items, page_one.pagination.has_next) == (4, True)


def test_after_end_plus_24_h_every_row_is_read_only() -> None:
    world = World(now=END + timedelta(hours=24))
    world.going("Aru")

    items = world.roster().items

    assert [item.editable for item in items] == [False, False]


@pytest.mark.parametrize(
    ("setup", "code"),
    [
        ("stranger", "NOT_EVENT_ORGANIZER"),
        ("missing", "EVENT_NOT_FOUND"),
        ("cancelled", "ATTENDANCE_NOT_AVAILABLE"),
        ("before_start", "CHECK_OFF_NOT_OPEN"),
        ("sort_key", "INVALID_SORT_KEY"),
    ],
)
def test_the_roster_refusals(setup: str, code: str) -> None:
    world = World(now=START - timedelta(seconds=1) if setup == "before_start" else START)
    if setup == "missing":
        world.events.events.clear()
    if setup == "cancelled":
        world.events.add(replace(world.event, state="cancelled", cancelled_at=START))

    def call() -> Any:
        if setup == "stranger":
            return world.roster(user_id=uuid4())
        if setup == "sort_key":
            return world.roster(sort_key="joined_at")
        return world.roster()

    assert _code(call) == code


# --- check-off ----------------------------------------------------------------------------


def test_ticking_creates_check_off_records_logged_and_emitted_and_returns_the_summary() -> None:
    world = World()
    world.record(world.organizer, AttendanceMethod.AUTHOR, author=True)
    aru, bolat = world.going("Aru"), world.going("Bolat")
    world.going("Dana")

    summary = world.check_off(mark=[aru, bolat])

    assert (summary.marked_count, summary.total_count) == (3, 4)
    assert world.active_methods(aru) == frozenset({CHECKOFF})
    created = asyncio.run(world.records.get_active(world.event_id, aru))
    assert created is not None and created.created_by == world.organizer
    assert {
        (log.user_id, log.action, log.method, log.actor_kind) for log in world.records.logs
    } == {
        (aru, CorrectionAction.ADD, CHECKOFF, CorrectionActorKind.ORGANIZER),
        (bolat, CorrectionAction.ADD, CHECKOFF, CorrectionActorKind.ORGANIZER),
    }
    assert all(log.actor_id == world.organizer and log.reason is None for log in world.records.logs)
    assert [event.name for event in world.outbox.events] == [RECORD_CREATED, RECORD_CREATED]
    assert world.outbox.events[0].payload["methods"] == ["check_off"]
    assert world.states.locked == [world.event_id]
    assert world.unit_of_work.commits == 1


def test_ticking_a_qr_record_merges_check_off_without_a_second_created_event() -> None:
    world = World()
    aru = world.going("Aru")
    world.record(aru, QR)

    world.check_off(mark=[aru])

    assert world.active_methods(aru) == frozenset({QR, CHECKOFF})
    assert [(log.action, log.method) for log in world.records.logs] == [
        (CorrectionAction.ADD, CHECKOFF)
    ]
    assert world.outbox.events == []


def test_a_resent_request_changes_nothing() -> None:
    world = World()
    aru, bolat = world.going("Aru"), world.going("Bolat")
    world.record(aru, CHECKOFF)

    world.check_off(mark=[aru], unmark=[bolat])

    assert world.records.logs == []
    assert world.outbox.events == []
    assert world.unit_of_work.commits == 1


def test_unticking_a_check_off_record_removes_it_without_a_confirmation() -> None:
    world = World()
    aru = world.going("Aru")
    world.record(aru, CHECKOFF)

    summary = world.check_off(unmark=[aru])

    assert world.active_methods(aru) is None
    assert summary.marked_count == 0
    [log] = world.records.logs
    assert (log.action, log.method, log.actor_kind) == (
        CorrectionAction.REMOVE,
        CHECKOFF,
        CorrectionActorKind.ORGANIZER,
    )
    [event] = world.outbox.events
    assert event.name == RECORD_REMOVED
    assert (event.payload["user_id"], event.payload["actor_kind"], event.payload["is_author"]) == (
        aru,
        "organizer",
        False,
    )
    assert event.payload["removed_at"] == world.now


@pytest.mark.parametrize("methods", [(QR,), (QR, CHECKOFF)])
def test_unticking_a_qr_record_needs_the_confirmation_and_changes_nothing_without_it(
    methods: tuple[AttendanceMethod, ...],
) -> None:
    world = World()
    aru, bolat = world.going("Aru"), world.going("Bolat")
    world.record(aru, *methods)

    code = _code(lambda: world.check_off(mark=[bolat], unmark=[aru]))

    assert code == "ATTENDANCE_QR_REMOVAL_CONFIRMATION_REQUIRED"
    assert world.active_methods(aru) == frozenset(methods)
    assert world.active_methods(bolat) is None
    assert (world.records.logs, world.outbox.events, world.unit_of_work.commits) == ([], [], 0)


def test_a_confirmed_qr_removal_logs_one_row_per_method_and_one_removed_event() -> None:
    world = World()
    aru = world.going("Aru")
    world.record(aru, QR, CHECKOFF)

    world.check_off(unmark=[aru], confirm=True)

    assert world.active_methods(aru) is None
    assert [(log.action, log.method) for log in world.records.logs] == [
        (CorrectionAction.REMOVE, QR),
        (CorrectionAction.REMOVE, CHECKOFF),
    ]
    assert [event.name for event in world.outbox.events] == [RECORD_REMOVED]


def test_a_removed_person_can_be_ticked_again_as_a_new_record() -> None:
    world = World()
    aru = world.going("Aru")
    world.record(aru, CHECKOFF)
    world.check_off(unmark=[aru])

    world.check_off(mark=[aru])

    assert world.active_methods(aru) == frozenset({CHECKOFF})
    assert len([r for r in world.records.records if r.user_id == aru]) == 2


@pytest.mark.parametrize(
    ("now", "code"),
    [
        (START - timedelta(seconds=1), "CHECK_OFF_NOT_OPEN"),
        (END + timedelta(hours=24), "CHECK_OFF_WINDOW_CLOSED"),
    ],
)
def test_the_check_off_window(now: datetime, code: str) -> None:
    world = World(now=now)
    aru = world.going("Aru")

    assert _code(lambda: world.check_off(mark=[aru])) == code
    assert world.states.locked == []


def test_the_window_opens_at_the_start_and_is_open_just_before_end_plus_24_h() -> None:
    for now in (START, END + timedelta(hours=24) - timedelta(seconds=1)):
        world = World(now=now)
        aru = world.going("Aru")
        world.check_off(mark=[aru])
        assert world.active_methods(aru) == frozenset({CHECKOFF})


@pytest.mark.parametrize("which", ["mark", "unmark"])
def test_the_organizer_row_cannot_change(which: str) -> None:
    world = World()
    world.record(world.organizer, AttendanceMethod.AUTHOR, author=True)
    lists = {which: [world.organizer]}

    assert _code(lambda: world.check_off(**lists)) == "ATTENDANCE_AUTHOR_RECORD_LOCKED"
    assert world.active_methods(world.organizer) == frozenset({AttendanceMethod.AUTHOR})


@pytest.mark.parametrize("which", ["mark", "unmark"])
def test_only_going_participants_are_ticked_or_unticked(which: str) -> None:
    world = World()
    aru = world.going("Aru")
    waitlisted = uuid4()
    lists = (
        {"mark": [aru], which: [waitlisted]} if which == "unmark" else {"mark": [aru, waitlisted]}
    )

    assert _code(lambda: world.check_off(**lists)) == "ATTENDANCE_USER_NOT_PARTICIPANT"
    assert world.active_methods(aru) is None
    assert world.unit_of_work.commits == 0


@pytest.mark.parametrize(
    ("setup", "code"),
    [
        ("stranger", "NOT_EVENT_ORGANIZER"),
        ("missing", "EVENT_NOT_FOUND"),
        ("cancelled_event", "ATTENDANCE_NOT_AVAILABLE"),
        ("cancelled_state", "ATTENDANCE_NOT_AVAILABLE"),
    ],
)
def test_the_check_off_refusals(setup: str, code: str) -> None:
    world = World()
    aru = world.going("Aru")
    user_id = uuid4() if setup == "stranger" else None
    if setup == "missing":
        world.events.events.clear()
    if setup == "cancelled_event":
        world.events.add(replace(world.event, state="cancelled", cancelled_at=START))
    if setup == "cancelled_state":
        asyncio.run(world.states.set_cancelled(world.event_id, cancelled_at=START, now=START))

    assert _code(lambda: world.check_off(mark=[aru], user_id=user_id)) == code
    assert world.active_methods(aru) is None


def test_the_removal_event_names_staff_for_a_moderator_and_refuses_other_actors() -> None:
    assert removal_event_actor_kind(CorrectionActorKind.ORGANIZER) == "organizer"
    assert removal_event_actor_kind(CorrectionActorKind.MODERATOR) == "staff"
    for actor in (CorrectionActorKind.PARTICIPANT, CorrectionActorKind.SYSTEM):
        with pytest.raises(ValueError):
            removal_event_actor_kind(actor)


def test_a_person_who_left_after_scanning_can_still_be_unticked_but_not_ticked() -> None:
    world = World()
    left = world.people.name(uuid4(), "Dana")
    world.record(left, QR)

    assert _code(lambda: world.check_off(mark=[left])) == "ATTENDANCE_USER_NOT_PARTICIPANT"
    world.check_off(unmark=[left], confirm=True)

    assert world.active_methods(left) is None
    assert [event.name for event in world.outbox.events] == [RECORD_REMOVED]


def test_a_stranger_with_an_unknown_sort_key_gets_the_access_error_first() -> None:
    world = World()

    assert _code(lambda: world.roster(user_id=uuid4(), sort_key="joined_at")) == (
        "NOT_EVENT_ORGANIZER"
    )
