"""CAP-9 with doubles: `admin_attendances_get_event_attendance` and
`admin_attendances_create_correction` (BRQ-13 S7, R13, A19, A20, A21, A22, AC15, AC16, AC17;
BRQ-06 S3 step 2, R5, R6, A8, A9, AC8). The SQL, the transaction, the audits service and the API
run against PostgreSQL in `tests/attendances/integration/test_staff_attendance_integration.py`."""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.admin.audit import AdminAuditContext
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.enums import StaffRole
from app.common.contracts.attendance_records import RecordingStatus
from app.common.contracts.attendances_events import RECORDING_CORRECTED
from app.common.contracts.open_matters import OpenMatter
from app.common.contracts.staff_credentials import StaffAccountState
from app.common.exceptions.base import ApplicationError
from app.modules.attendances.application.dto import CorrectionCommand, StaffAttendanceDto
from app.modules.attendances.application.use_cases.create_correction import (
    CreateCorrectionUseCase,
)
from app.modules.attendances.application.use_cases.get_event_attendance import (
    GetEventAttendanceUseCase,
)
from app.modules.attendances.domain.entities import AttendanceRecord, CorrectionLogEntry
from app.modules.attendances.domain.enums import (
    AttendanceMethod,
    CorrectionAction,
    CorrectionActorKind,
    StaffReadOnlyReason,
)
from app.modules.attendances.domain.events import RECORD_CREATED, RECORD_REMOVED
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
AFTER_WINDOW = END + timedelta(hours=24, minutes=10)
QR = AttendanceMethod.QR
CHECKOFF = AttendanceMethod.CHECKOFF
MODERATOR = AttendanceMethod.MODERATOR
ADD = CorrectionAction.ADD
REMOVE = CorrectionAction.REMOVE
REASON = "The participant showed a photo from the meetup"


class Steps:
    def __init__(self) -> None:
        self.steps: list[str] = []


class StepOutbox(RecordingOutbox):
    def __init__(self, steps: Steps) -> None:
        super().__init__()
        self._steps = steps

    async def emit(self, event: Any) -> Any:
        self._steps.steps.append(f"emit:{event.name}")
        return await super().emit(event)


class AuditDouble:
    def __init__(self, steps: Steps, fail: bool = False) -> None:
        self._steps = steps
        self.fail = fail
        self.entries: list[Any] = []

    async def record_action(self, session: Any, entry: Any) -> UUID:
        self._steps.steps.append("audit")
        if self.fail:
            raise RuntimeError("audit insert failed")
        self.entries.append(entry)
        return uuid4()

    async def record_access(self, session: Any, entry: Any) -> UUID:
        raise AssertionError("the attendance tab writes no access entry")


class Credentials:
    def __init__(self, staff_id: UUID) -> None:
        self.staff_id = staff_id

    async def get_staff_accounts(self, ids: Sequence[UUID]) -> Mapping[UUID, StaffAccountState]:
        return {self.staff_id: StaffAccountState("s@example.test", "active", False, None)}


class StepUnitOfWork:
    def __init__(self, steps: Steps) -> None:
        self._steps = steps

    async def commit(self) -> None:
        self._steps.steps.append("commit")

    async def rollback(self) -> None:
        self._steps.steps.append("rollback")


class OpenMatters:
    def __init__(self) -> None:
        self.by_user: dict[UUID, list[UUID]] = {}

    async def get_open_matters(self, user_id: UUID) -> tuple[OpenMatter, ...]:
        return tuple(
            OpenMatter(case_id, "events", "event", ()) for case_id in self.by_user.get(user_id, [])
        )

    async def is_linked_case(self, user_id: UUID, case_id: UUID) -> bool:
        return case_id in self.by_user.get(user_id, [])


class World:
    """An evaluated event (end + 24 h passed), its Organizer and a moderator."""

    def __init__(self, now: datetime = AFTER_WINDOW, *, evaluated: bool = True) -> None:
        self.now = now
        self.organizer = uuid4()
        self.event = make_event_facts(organizer_id=self.organizer, start_at=START)
        self.events = FakeEventReader(self.event)
        self.states = InMemoryEventStateRepository()
        asyncio.run(
            self.states.insert_if_absent(
                event_id=self.event_id,
                organizer_id=self.organizer,
                start_at=START,
                end_at=END,
                now=START,
            )
        )
        if evaluated:
            asyncio.run(
                self.states.mark_evaluated(
                    self.event_id,
                    recording_status=RecordingStatus.NOT_RECORDED,
                    confirmations_count=4,
                    now=END + timedelta(hours=24),
                )
            )
        self.records = InMemoryRecordRepository()
        self.memberships = FakeMembershipReader()
        self.people = FakePersonReader()
        self.people.name(self.organizer, "Zarina")
        self.open_matters = OpenMatters()
        self.steps = Steps()
        self.outbox = StepOutbox(self.steps)
        self.staff = StaffPrincipal(
            user_id=self.people.name(uuid4(), "Moderator Mira"),
            session_id=uuid4(),
            role=StaffRole.MODERATOR,
            authorization_version=1,
        )
        self.audit = AuditDouble(self.steps)

    @property
    def event_id(self) -> UUID:
        return self.event.event_id

    def going(self, name: str) -> UUID:
        user_id = self.people.name(uuid4(), name)
        self.memberships.join(self.event_id, user_id)
        return user_id

    def record(self, user_id: UUID, *methods: AttendanceMethod) -> AttendanceRecord:
        return self.records.add(
            make_record(event_id=self.event_id, user_id=user_id, methods=frozenset(methods or {QR}))
        )

    def author_record(self) -> AttendanceRecord:
        return self.records.add(
            make_record(
                event_id=self.event_id,
                user_id=self.organizer,
                methods=frozenset({AttendanceMethod.AUTHOR}),
                is_author=True,
                created_at=START,
            )
        )

    def as_role(self, role: StaffRole) -> StaffPrincipal:
        return replace(self.staff, role=role)

    def tab(self, role: StaffRole = StaffRole.MODERATOR) -> StaffAttendanceDto:
        use_case = GetEventAttendanceUseCase(
            self.states,
            self.records,
            self.events,
            self.memberships,
            self.people,
            clock=lambda: self.now,
        )
        return asyncio.run(use_case.execute(self.as_role(role), self.event_id))

    def correct(
        self,
        action: CorrectionAction,
        user_id: UUID,
        reason: str | None = REASON,
        case_id: UUID | None = None,
    ) -> StaffAttendanceDto:
        use_case = CreateCorrectionUseCase(
            self.states,
            self.records,
            self.events,
            self.memberships,
            self.people,
            self.open_matters,
            self.outbox,
            AdminAuditContext(
                service=self.audit,
                session_maker=None,  # type: ignore[arg-type]
                credentials=Credentials(self.staff.user_id),
            ),
            None,  # type: ignore[arg-type]
            StepUnitOfWork(self.steps),
            clock=lambda: self.now,
        )
        return asyncio.run(
            use_case.execute(
                self.staff, self.event_id, CorrectionCommand(action, user_id, reason, case_id)
            )
        )

    def refused(self, code: str, action: CorrectionAction, user_id: UUID, **kwargs: Any) -> None:
        with pytest.raises(ApplicationError) as error:
            self.correct(action, user_id, **kwargs)
        assert error.value.code == code
        self.assert_nothing_written()

    def assert_nothing_written(self) -> None:
        assert self.records.logs == []
        assert self.outbox.events == []
        assert self.audit.entries == []
        assert "commit" not in self.steps.steps


# --- the correction --------------------------------------------------------------------------


def test_a_staff_add_creates_a_moderator_record_recomputes_the_status_and_audits_last() -> None:
    world = World()
    ann = world.going("Ann")
    case_id = uuid4()
    world.open_matters.by_user[ann] = [case_id]

    tab = world.correct(ADD, ann, reason=f"  {REASON}  ", case_id=case_id)

    record = asyncio.run(world.records.get_active(world.event_id, ann))
    assert record is not None
    assert record.methods == frozenset({MODERATOR})
    assert record.created_by == world.staff.user_id
    assert world.records.logs == [
        CorrectionLogEntry(
            record_id=record.id,
            event_id=world.event_id,
            user_id=ann,
            actor_id=world.staff.user_id,
            actor_kind=CorrectionActorKind.MODERATOR,
            action=ADD,
            method=MODERATOR,
            created_at=world.now,
            reason=REASON,
            case_id=case_id,
        )
    ]
    assert world.steps.steps == [
        f"emit:{RECORD_CREATED}",
        f"emit:{RECORDING_CORRECTED}",
        "audit",
        "commit",
    ]
    created, corrected = world.outbox.events
    assert created.payload["methods"] == ["moderator"]
    assert corrected.payload == {
        "event_id": world.event_id,
        "organizer_id": world.organizer,
        "start_at": START,
        "recording_status": "recorded",
        "participant_user_ids": [ann],
        "confirmations_count": 4,
        "corrected_at": world.now,
    }
    assert world.states.rows[world.event_id].recording_status is RecordingStatus.RECORDED
    (entry,) = world.audit.entries
    assert (entry.action, entry.module, entry.object_type, entry.object_id) == (
        "attendances.record.added",
        "attendances",
        "attendance_record",
        record.id,
    )
    assert (entry.reason, entry.case_id, entry.actor.actor_id) == (
        REASON,
        case_id,
        world.staff.user_id,
    )
    assert tab.recording_status is RecordingStatus.RECORDED
    assert tab.participant_records_count == 1
    (row,) = tab.participants
    assert row.record is not None
    assert row.record.created_by_kind is CorrectionActorKind.MODERATOR


def test_removing_the_last_record_logs_every_method_and_makes_the_event_not_recorded() -> None:
    world = World()
    ann = world.going("Ann")
    record = world.record(ann, QR, CHECKOFF)
    world.states.rows[world.event_id] = replace(
        world.states.rows[world.event_id], recording_status=RecordingStatus.RECORDED
    )

    tab = world.correct(REMOVE, ann)

    assert asyncio.run(world.records.get_active(world.event_id, ann)) is None
    assert [(log.action, log.method, log.actor_kind, log.reason) for log in world.records.logs] == [
        (REMOVE, QR, CorrectionActorKind.MODERATOR, REASON),
        (REMOVE, CHECKOFF, CorrectionActorKind.MODERATOR, REASON),
    ]
    removed, corrected = world.outbox.events
    assert removed.name == RECORD_REMOVED
    assert removed.payload["actor_kind"] == "staff"
    assert corrected.payload["recording_status"] == "not_recorded"
    assert corrected.payload["participant_user_ids"] == []
    assert world.states.rows[world.event_id].recording_status is RecordingStatus.NOT_RECORDED
    assert world.audit.entries[0].action == "attendances.record.removed"
    assert world.audit.entries[0].details["methods"] == ["checkoff", "qr"]
    assert world.audit.entries[0].details["previous_recording_status"] == "recorded"
    assert world.audit.entries[0].details["recording_status"] == "not_recorded"
    assert world.audit.entries[0].object_id == record.id
    assert tab.recording_status is RecordingStatus.NOT_RECORDED


def test_a_removal_that_leaves_other_records_keeps_the_event_recorded() -> None:
    world = World()
    ann, bob = world.going("Ann"), world.going("Bob")
    world.record(ann)
    world.record(bob)
    world.author_record()

    world.correct(REMOVE, ann)

    corrected = world.outbox.events[-1]
    assert corrected.payload["recording_status"] == "recorded"
    assert corrected.payload["participant_user_ids"] == [bob]


def test_only_the_author_record_left_makes_the_event_not_recorded() -> None:
    world = World()
    ann = world.going("Ann")
    world.record(ann)
    world.author_record()

    world.correct(REMOVE, ann)

    assert world.outbox.events[-1].payload["recording_status"] == "not_recorded"


@pytest.mark.parametrize(
    ("now", "evaluated"),
    [
        (END + timedelta(hours=23, minutes=59), True),
        (END + timedelta(hours=1), False),
        (AFTER_WINDOW, False),
    ],
)
def test_a_correction_inside_the_window_or_before_the_evaluation_is_refused(
    now: datetime, evaluated: bool
) -> None:
    world = World(now, evaluated=evaluated)
    ann = world.going("Ann")

    world.refused("ATTENDANCE_CORRECTION_WINDOW_OPEN", ADD, ann)


def test_the_window_opens_exactly_at_end_plus_24_hours() -> None:
    world = World(END + timedelta(hours=24))
    ann = world.going("Ann")

    world.correct(ADD, ann)

    assert world.records.logs[0].action is ADD


@pytest.mark.parametrize("reason", [None, "", "    ", "abcd", "  ab  ", "x" * 501])
def test_a_missing_short_or_long_reason_is_refused(reason: str | None) -> None:
    world = World()
    ann = world.going("Ann")

    world.refused("ATTENDANCE_CORRECTION_REASON_REQUIRED", ADD, ann, reason=reason)


def test_a_reason_of_500_characters_is_kept() -> None:
    world = World()
    ann = world.going("Ann")

    world.correct(ADD, ann, reason="y" * 500)

    assert world.records.logs[0].reason == "y" * 500


def test_a_case_that_is_no_open_matter_of_the_participant_or_organizer_is_refused() -> None:
    world = World()
    ann = world.going("Ann")
    world.open_matters.by_user[uuid4()] = [case_id := uuid4()]

    world.refused("ADMIN_CASE_LINK_INVALID", ADD, ann, case_id=case_id)


def test_a_case_about_the_organizer_links_the_correction() -> None:
    world = World()
    ann = world.going("Ann")
    world.open_matters.by_user[world.organizer] = [case_id := uuid4()]

    world.correct(ADD, ann, case_id=case_id)

    assert world.records.logs[0].case_id == case_id


@pytest.mark.parametrize("action", [ADD, REMOVE])
def test_the_organizers_automatic_record_is_locked(action: CorrectionAction) -> None:
    world = World()
    world.author_record()

    world.refused("ATTENDANCE_AUTHOR_RECORD_LOCKED", action, world.organizer)


@pytest.mark.parametrize("action", [ADD, REMOVE])
def test_a_person_neither_going_nor_holding_a_record_is_not_a_participant(
    action: CorrectionAction,
) -> None:
    world = World()
    stranger = world.people.name(uuid4(), "Stranger")

    world.refused("ATTENDANCE_USER_NOT_PARTICIPANT", action, stranger)


def test_a_record_of_a_person_who_left_can_still_be_removed() -> None:
    world = World()
    left = world.people.name(uuid4(), "Left")
    world.record(left)

    world.correct(REMOVE, left)

    assert asyncio.run(world.records.get_active(world.event_id, left)) is None


def test_adding_for_a_person_with_a_record_is_refused() -> None:
    world = World()
    ann = world.going("Ann")
    world.record(ann)

    world.refused("ATTENDANCE_RECORD_ALREADY_EXISTS", ADD, ann)


def test_adding_for_a_person_who_left_with_a_record_answers_already_exists() -> None:
    world = World()
    left = world.people.name(uuid4(), "Left")
    world.record(left)

    world.refused("ATTENDANCE_RECORD_ALREADY_EXISTS", ADD, left)


def test_removing_without_a_record_is_refused() -> None:
    world = World()
    ann = world.going("Ann")

    world.refused("ATTENDANCE_RECORD_NOT_FOUND", REMOVE, ann)


def test_a_record_removed_meanwhile_answers_not_found_and_rolls_back() -> None:
    world = World()
    ann = world.going("Ann")
    record = world.record(ann)

    async def already_removed(record_id: UUID, *, now: datetime) -> AttendanceRecord | None:
        return None

    world.records.remove_record = already_removed  # type: ignore[method-assign]

    with pytest.raises(ApplicationError) as error:
        world.correct(REMOVE, ann)

    assert error.value.code == "ATTENDANCE_RECORD_NOT_FOUND"
    assert world.steps.steps == ["rollback"]
    assert asyncio.run(world.records.get_active(world.event_id, ann)) == record


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"state": "cancelled", "cancelled_at": START}, "ATTENDANCE_NOT_AVAILABLE"),
        ({"state": "hidden"}, "ATTENDANCE_NOT_AVAILABLE"),
        ({"state": "completed"}, None),
    ],
)
def test_the_event_state_decides_availability(change: dict[str, Any], code: str | None) -> None:
    world = World()
    ann = world.going("Ann")
    world.events.add(replace(world.event, **change))

    if code is None:
        world.correct(ADD, ann)
        assert world.records.logs
    else:
        world.refused(code, ADD, ann)


def test_an_unknown_event_is_not_found() -> None:
    world = World()
    world.events.events.clear()

    world.refused("EVENT_NOT_FOUND", ADD, uuid4())


def test_a_state_cancelled_under_the_lock_is_not_available() -> None:
    world = World()
    ann = world.going("Ann")
    world.states.rows[world.event_id] = replace(
        world.states.rows[world.event_id], cancelled_at=START
    )

    world.refused("ATTENDANCE_NOT_AVAILABLE", ADD, ann)


def test_a_failing_audit_write_rolls_the_whole_correction_back() -> None:
    world = World()
    ann = world.going("Ann")
    world.audit.fail = True

    with pytest.raises(RuntimeError):
        world.correct(ADD, ann)

    assert world.steps.steps[-2:] == ["audit", "rollback"]
    assert "commit" not in world.steps.steps


def test_a_failing_tab_read_rolls_back_instead_of_failing_a_saved_correction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world = World()
    ann = world.going("Ann")

    async def failing_tab(*_args: Any, **_kwargs: Any) -> StaffAttendanceDto:
        raise RuntimeError("tab read failed")

    monkeypatch.setattr(
        "app.modules.attendances.application.use_cases.create_correction.load_staff_attendance",
        failing_tab,
    )

    with pytest.raises(RuntimeError):
        world.correct(ADD, ann)

    # The tab is read before the commit, so nothing is committed when the read fails.
    assert world.steps.steps[-1] == "rollback"
    assert "commit" not in world.steps.steps


def test_refusals_are_checked_in_contract_order() -> None:
    """Window, then reason, then case link, then the Organizer, then participation."""
    inside = World(END + timedelta(hours=1))
    inside.refused("ATTENDANCE_CORRECTION_WINDOW_OPEN", ADD, inside.organizer, reason=None)
    world = World()
    world.refused(
        "ATTENDANCE_CORRECTION_REASON_REQUIRED", ADD, world.organizer, reason="x", case_id=uuid4()
    )
    world.refused("ADMIN_CASE_LINK_INVALID", ADD, world.organizer, case_id=uuid4())
    world.refused("ATTENDANCE_AUTHOR_RECORD_LOCKED", ADD, world.organizer)


# --- the tab ---------------------------------------------------------------------------------


def test_the_tab_lists_the_organizer_locked_and_every_participant_with_history() -> None:
    world = World()
    world.author_record()
    ann, bob = world.going("ann"), world.going("Bob")
    world.record(bob, QR)
    left = world.people.name(uuid4(), "Carl")
    world.going("Dina")
    asyncio.run(
        world.records.add_correction_log(
            CorrectionLogEntry(
                record_id=uuid4(),
                event_id=world.event_id,
                user_id=left,
                actor_id=left,
                actor_kind=CorrectionActorKind.PARTICIPANT,
                action=ADD,
                method=QR,
                created_at=START,
            )
        )
    )
    unknown = uuid4()
    world.memberships.join(world.event_id, unknown)

    tab = world.tab()

    assert tab.author.user_id == world.organizer
    assert tab.author_record is not None
    assert tab.author_record.created_by_kind is CorrectionActorKind.SYSTEM
    assert [row.person.display_name for row in tab.participants] == [
        "ann",
        "Bob",
        "Carl",
        "Dina",
        "",
    ]
    assert tab.participants[-1].person.is_deleted is True
    assert tab.participants[-1].person.user_id == unknown
    assert tab.participants[0].person.user_id == ann
    bob_row = tab.participants[1]
    assert bob_row.record is not None
    assert bob_row.record.created_by_kind is CorrectionActorKind.PARTICIPANT
    carl_row = tab.participants[2]
    assert carl_row.record is None
    assert [c.actor_kind for c in carl_row.corrections] == [CorrectionActorKind.PARTICIPANT]
    assert tab.participant_records_count == 1
    assert tab.confirmations_count == 4
    assert tab.window_closes_at == END + timedelta(hours=24)
    assert (tab.editable, tab.read_only_reason) == (True, None)


def test_the_created_by_kind_follows_the_add_that_created_the_record() -> None:
    world = World()
    ann = world.going("Ann")
    world.correct(ADD, ann)
    bob = world.going("Bob")
    world.records.add(make_record(event_id=world.event_id, user_id=bob, created_by=world.organizer))

    tab = world.tab()

    kinds = {
        row.person.user_id: row.record.created_by_kind for row in tab.participants if row.record
    }
    assert kinds == {ann: CorrectionActorKind.MODERATOR, bob: CorrectionActorKind.ORGANIZER}
    (ann_row,) = [row for row in tab.participants if row.person.user_id == ann]
    assert ann_row.corrections[0].actor.display_name == "Moderator Mira"


@pytest.mark.parametrize(
    ("now", "evaluated", "role", "expected"),
    [
        (END + timedelta(hours=2), False, StaffRole.MODERATOR, StaffReadOnlyReason.INSIDE_WINDOW),
        (END + timedelta(hours=2), False, StaffRole.SUPPORT, StaffReadOnlyReason.INSIDE_WINDOW),
        (AFTER_WINDOW, False, StaffRole.ADMIN, StaffReadOnlyReason.INSIDE_WINDOW),
        (AFTER_WINDOW, True, StaffRole.SUPPORT, StaffReadOnlyReason.ROLE_READ_ONLY),
        (AFTER_WINDOW, True, StaffRole.SUPER_ADMIN, None),
        (AFTER_WINDOW, True, StaffRole.ADMIN, None),
        (AFTER_WINDOW, True, StaffRole.MODERATOR, None),
    ],
)
def test_editable_needs_the_closed_window_and_a_correcting_role(
    now: datetime, evaluated: bool, role: StaffRole, expected: StaffReadOnlyReason | None
) -> None:
    world = World(now, evaluated=evaluated)

    tab = world.tab(role)

    assert (tab.editable, tab.read_only_reason) == (expected is None, expected)


def test_before_the_start_the_author_row_has_no_record() -> None:
    world = World(START - timedelta(hours=1), evaluated=False)

    tab = world.tab()

    assert tab.author_record is None
    assert tab.recording_status is RecordingStatus.PENDING
    assert tab.confirmations_count is None


def test_a_cancelled_event_has_no_tab() -> None:
    world = World()
    world.events.add(replace(world.event, state="cancelled", cancelled_at=START))

    with pytest.raises(ApplicationError) as error:
        world.tab()

    assert error.value.code == "ATTENDANCE_NOT_AVAILABLE"


def test_an_evaluation_reset_seen_under_the_lock_keeps_the_window_open() -> None:
    world = World()
    ann = world.going("Ann")
    evaluated = world.states.rows[world.event_id]
    get = world.states.get

    async def locked_read(event_id: UUID, *, for_update: bool = False) -> Any:
        row = await get(event_id, for_update=for_update)
        return replace(evaluated, evaluated_at=None) if for_update else row

    world.states.get = locked_read  # type: ignore[method-assign]

    world.refused("ATTENDANCE_CORRECTION_WINDOW_OPEN", ADD, ann)


def test_the_created_by_kind_is_the_first_add_of_a_merged_record() -> None:
    world = World()
    ann = world.going("Ann")
    record = world.record(ann, QR, CHECKOFF)
    for minutes, method, actor, kind in (
        (5, QR, ann, CorrectionActorKind.PARTICIPANT),
        (50, CHECKOFF, world.organizer, CorrectionActorKind.ORGANIZER),
    ):
        asyncio.run(
            world.records.add_correction_log(
                CorrectionLogEntry(
                    record_id=record.id,
                    event_id=world.event_id,
                    user_id=ann,
                    actor_id=actor,
                    actor_kind=kind,
                    action=ADD,
                    method=method,
                    created_at=START + timedelta(minutes=minutes),
                )
            )
        )

    (row,) = world.tab().participants

    assert row.record is not None
    assert row.record.created_by_kind is CorrectionActorKind.PARTICIPANT
    assert [c.method for c in row.corrections] == [QR, CHECKOFF]
