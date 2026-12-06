"""CAP-4 use cases with doubles: the QR code, the caller's own record and the Organizer summary
(BRQ-06 S1 steps 1 and 3, S2 step 2, S4 step 1, R1, R2, R3, R6, R8, R11, A9, AC14, AC15)."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.contracts.attendance_records import RecordingStatus
from app.common.contracts.event_facts import EventFacts
from app.common.contracts.event_membership import ViewerRelation
from app.common.exceptions.base import ApplicationError
from app.modules.attendances.application.use_cases.get_my_attendance import (
    GetMyAttendanceUseCase,
)
from app.modules.attendances.application.use_cases.get_qr_code import GetQrCodeUseCase
from app.modules.attendances.application.use_cases.get_summary import GetSummaryUseCase
from app.modules.attendances.domain.enums import AttendanceMethod
from app.modules.attendances.domain.rules.windows import CheckOffPhase, QrState
from app.modules.attendances.infrastructure.integrations.hmac_qr_token_signer import (
    HmacQrTokenSigner,
)
from tests.attendances.fakes import (
    FakeBlockReader,
    FakeEventReader,
    FakeJoinRightReader,
    FakeMembershipReader,
    InMemoryEventStateRepository,
    InMemoryRecordRepository,
    make_event_facts,
    make_record,
)

START = datetime(2027, 3, 1, 15, 0, tzinfo=UTC)
END = START + timedelta(hours=2)
SIGNER_SEED = "synthetic-attendance-qr-secret-of-32-bytes"


class World:
    def __init__(self, now: datetime = START) -> None:
        self.now = now
        self.organizer = uuid4()
        self.event = make_event_facts(organizer_id=self.organizer, start_at=START)
        self.events = FakeEventReader(self.event)
        self.states = InMemoryEventStateRepository()
        self.records = InMemoryRecordRepository()
        self.memberships = FakeMembershipReader()
        self.blocks = FakeBlockReader()
        self.join_rights = FakeJoinRightReader()
        self.signer = HmacQrTokenSigner(SIGNER_SEED)
        asyncio.run(
            self.states.insert_if_absent(
                event_id=self.event.event_id,
                organizer_id=self.organizer,
                start_at=START,
                end_at=END,
                now=START - timedelta(days=3),
            )
        )

    @property
    def event_id(self) -> UUID:
        return self.event.event_id

    def replace_event(self, **changes: Any) -> EventFacts:
        self.event = self.events.add(replace(self.event, **changes))
        return self.event

    def qr(self, user_id: UUID | None = None) -> Any:
        use_case = GetQrCodeUseCase(
            self.states,
            self.records,
            self.events,
            self.memberships,
            self.signer,
            clock=lambda: self.now,
        )
        return asyncio.run(use_case.execute(user_id or self.organizer, self.event_id))

    def summary(self, user_id: UUID | None = None) -> Any:
        use_case = GetSummaryUseCase(
            self.states, self.records, self.events, self.memberships, clock=lambda: self.now
        )
        return asyncio.run(use_case.execute(user_id or self.organizer, self.event_id))

    def me(self, user_id: UUID) -> Any:
        use_case = GetMyAttendanceUseCase(
            self.records, self.events, self.memberships, self.blocks, self.join_rights
        )
        return asyncio.run(use_case.execute(user_id, self.event_id))


def _code(call: Any) -> str:
    with pytest.raises(ApplicationError) as error:
        call()
    return error.value.code


def test_the_organizer_gets_a_derived_token_the_window_and_counters_without_the_organizer() -> None:
    world = World(now=START - timedelta(minutes=30))
    going = [uuid4(), uuid4(), uuid4()]
    world.memberships.join(world.event_id, *going)
    world.records.add(make_record(event_id=world.event_id, user_id=going[0]))
    world.records.add(
        make_record(
            event_id=world.event_id,
            user_id=world.organizer,
            methods=frozenset({AttendanceMethod.AUTHOR}),
            is_author=True,
        )
    )
    world.records.add(make_record(event_id=world.event_id, user_id=going[1], removed_at=START))

    code = world.qr()

    assert code.token == world.signer.sign(world.event_id, 1)
    assert world.signer.read(code.token) is not None
    assert (code.valid_from, code.valid_to) == (
        START - timedelta(hours=1),
        END + timedelta(hours=2),
    )
    assert code.state is QrState.ACTIVE
    assert (code.participant_records_count, code.participants_count) == (1, 3)


def test_the_token_follows_the_state_row_key_version() -> None:
    world = World()
    world.states.rows[world.event_id] = replace(world.states.rows[world.event_id], qr_key_version=4)

    claims = world.signer.read(world.qr().token)

    assert claims is not None and claims.key_version == 4


@pytest.mark.parametrize(
    ("now", "state"),
    [
        (START - timedelta(hours=2), QrState.NOT_YET_VALID),
        (END + timedelta(hours=3), QrState.EXPIRED),
    ],
)
def test_the_qr_state_outside_the_window(now: datetime, state: QrState) -> None:
    assert World(now=now).qr().state is state


def test_the_live_event_times_win_over_the_state_row() -> None:
    world = World()
    moved = START + timedelta(days=1)
    world.replace_event(start_at=moved, end_at=moved + timedelta(hours=3))

    code = world.qr()

    assert code.valid_from == moved - timedelta(hours=1)
    assert code.valid_to == moved + timedelta(hours=5)


@pytest.mark.parametrize("operation", ["qr", "summary"])
def test_organizer_operations_refuse_in_contract_order(operation: str) -> None:
    world = World()
    call = getattr(world, operation)

    assert _code(lambda: call(uuid4())) == "NOT_EVENT_ORGANIZER"
    world.events.events.clear()
    assert _code(call) == "EVENT_NOT_FOUND"


@pytest.mark.parametrize("operation", ["qr", "summary"])
@pytest.mark.parametrize(
    "change",
    [
        {"state": "cancelled", "cancelled_at": START},
        {"cancelled_at": START},
        {"state": "hidden"},
        {"state": "draft"},
        {"state": "under_review"},
    ],
)
def test_attendance_is_not_available_for_a_cancelled_or_frozen_event(
    operation: str, change: dict[str, Any]
) -> None:
    world = World()
    world.replace_event(**change)

    assert _code(getattr(world, operation)) == "ATTENDANCE_NOT_AVAILABLE"


@pytest.mark.parametrize("operation", ["qr", "summary"])
def test_attendance_is_not_available_without_a_state_or_with_a_cancelled_state(
    operation: str,
) -> None:
    world = World()
    world.states.rows[world.event_id] = replace(
        world.states.rows[world.event_id], cancelled_at=START
    )
    assert _code(getattr(world, operation)) == "ATTENDANCE_NOT_AVAILABLE"
    world.states.rows.clear()
    assert _code(getattr(world, operation)) == "ATTENDANCE_NOT_AVAILABLE"


def test_a_completed_event_still_answers() -> None:
    world = World(now=END + timedelta(hours=30))
    world.replace_event(state="completed")

    assert world.summary().phase is CheckOffPhase.CLOSED
    assert world.qr().state is QrState.EXPIRED


def test_the_summary_counts_the_organizer_in_n_and_m_and_has_no_percent() -> None:
    world = World(now=START + timedelta(minutes=10))
    going = [uuid4(), uuid4()]
    world.memberships.join(world.event_id, *going)
    world.records.add(
        make_record(
            event_id=world.event_id,
            user_id=world.organizer,
            methods=frozenset({AttendanceMethod.AUTHOR}),
            is_author=True,
        )
    )
    world.records.add(make_record(event_id=world.event_id, user_id=going[0]))

    summary = world.summary()

    assert (summary.marked_count, summary.total_count) == (2, 3)
    assert summary.phase is CheckOffPhase.MARKING
    assert (summary.check_off_opens_at, summary.check_off_closes_at) == (
        START,
        END + timedelta(hours=24),
    )
    assert summary.recording_status is RecordingStatus.PENDING
    assert not any("percent" in name for name in summary.__slots__)


def test_before_the_author_record_the_organizer_counts_only_in_m() -> None:
    world = World(now=START - timedelta(minutes=10))
    world.memberships.join(world.event_id, uuid4())

    summary = world.summary()

    assert (summary.marked_count, summary.total_count) == (0, 2)
    assert summary.phase is CheckOffPhase.BEFORE_START


def test_the_closed_phase_answers_the_evaluated_status() -> None:
    world = World(now=END + timedelta(hours=25))
    world.states.rows[world.event_id] = replace(
        world.states.rows[world.event_id], recording_status=RecordingStatus.NOT_RECORDED
    )

    summary = world.summary()

    assert summary.phase is CheckOffPhase.CLOSED
    assert summary.recording_status is RecordingStatus.NOT_RECORDED


def test_my_attendance_answers_my_record_and_the_qr_window() -> None:
    world = World()
    me = uuid4()
    world.memberships.join(world.event_id, me)
    world.records.add(
        make_record(
            event_id=world.event_id,
            user_id=me,
            methods=frozenset({AttendanceMethod.QR, AttendanceMethod.CHECKOFF}),
            created_at=START + timedelta(minutes=3),
        )
    )
    world.records.add(make_record(event_id=world.event_id, user_id=uuid4()))

    mine = world.me(me)

    assert mine.event_id == world.event_id
    assert mine.record is not None
    assert mine.record.methods == {AttendanceMethod.QR, AttendanceMethod.CHECKOFF}
    assert mine.record.recorded_at == START + timedelta(minutes=3)
    assert (mine.qr_valid_from, mine.qr_valid_to) == (
        START - timedelta(hours=1),
        END + timedelta(hours=2),
    )


def test_my_attendance_without_a_record_or_with_a_removed_one_is_null() -> None:
    world = World()
    me = uuid4()
    world.records.add(make_record(event_id=world.event_id, user_id=me, removed_at=START))

    assert world.me(me).record is None


def test_my_attendance_still_answers_for_a_cancelled_event() -> None:
    world = World()
    world.replace_event(state="cancelled", cancelled_at=START)

    assert world.me(uuid4()).record is None


def test_my_attendance_hides_events_the_caller_may_not_see() -> None:
    world = World()
    stranger = uuid4()

    world.events.events.clear()
    assert _code(lambda: world.me(stranger)) == "EVENT_NOT_FOUND"

    world.events.add(world.event)
    world.blocks.pairs.add((world.organizer, stranger))
    assert _code(lambda: world.me(stranger)) == "EVENT_NOT_FOUND"
    world.blocks.pairs.clear()

    for state in ("draft", "under_review", "hidden"):
        world.replace_event(state=state)
        assert _code(lambda: world.me(stranger)) == "EVENT_NOT_FOUND"
        assert world.me(world.organizer).record is None


def test_a_private_event_answers_only_with_a_relation_or_a_record() -> None:
    world = World()
    world.replace_event(type="private")
    stranger, waitlisted, recorded, link = uuid4(), uuid4(), uuid4(), uuid4()
    world.memberships.relations[(world.event_id, waitlisted)] = ViewerRelation.WAITLISTED
    world.records.add(make_record(event_id=world.event_id, user_id=recorded))
    world.join_rights.granted.add((world.event_id, link))

    assert _code(lambda: world.me(stranger)) == "EVENT_NOT_FOUND"
    assert world.me(waitlisted).record is None
    assert world.me(link).record is None
    assert world.me(recorded).record is not None
    assert world.me(world.organizer).record is None
