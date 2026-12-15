"""CAP-5 `attendances_submit_scan` with doubles, in the order of attendances-design.md "Order of
a scan" (BRQ-06 S1 steps 2-3, A1, A2, A3, A6, R1, R2, R4, R10, AC1-AC3, AC12; BRQ-05 A13, AC16).
The idempotency replay and the transaction run against PostgreSQL in
`tests/attendances/integration/test_submit_scan_integration.py`."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.common.contracts.scanner_join import ScannerJoinRefusal
from app.common.exceptions.base import ApplicationError
from app.common.idempotency.entities import StoredResponse
from app.modules.attendances.api.schemas import scan_response_body
from app.modules.attendances.application.dto import SubmitScanCommand
from app.modules.attendances.application.use_cases.submit_scan import SubmitScanUseCase
from app.modules.attendances.domain.enums import (
    AttendanceMethod,
    CorrectionAction,
    CorrectionActorKind,
)
from app.modules.attendances.domain.events import RECORD_CREATED
from app.modules.attendances.domain.rules.scan_join_refusal import scan_join_refusal_code
from app.modules.attendances.infrastructure.integrations.hmac_qr_token_signer import (
    HmacQrTokenSigner,
)
from tests.attendances.fakes import (
    FakeEventReader,
    FakeMembershipReader,
    FakeScannerJoinService,
    InMemoryEventStateRepository,
    InMemoryRecordRepository,
    RecordingOutbox,
    make_event_facts,
    make_record,
)

START = datetime(2027, 3, 1, 15, 0, tzinfo=UTC)
END = START + timedelta(hours=2)
SIGNER_SEED = "synthetic-attendance-qr-secret-of-32-bytes"


class RecordingCompletion:
    def __init__(self) -> None:
        self.recorded: list[tuple[int, Any]] = []

    async def record(self, status_code: int, body: Any = None) -> StoredResponse:
        self.recorded.append((status_code, body))
        return StoredResponse(status_code=status_code, body=body)


class CountingUnitOfWork:
    def __init__(self) -> None:
        self.commits = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        raise AssertionError("the use case never rolls back itself")


class World:
    def __init__(self, now: datetime = START - timedelta(minutes=10)) -> None:
        self.now = now
        self.organizer = uuid4()
        self.user = uuid4()
        self.event = make_event_facts(organizer_id=self.organizer, start_at=START)
        self.events = FakeEventReader(self.event)
        self.states = InMemoryEventStateRepository()
        self.records = InMemoryRecordRepository()
        self.memberships = FakeMembershipReader()
        self.scanner_join = FakeScannerJoinService()
        self.signer = HmacQrTokenSigner(SIGNER_SEED)
        self.outbox = RecordingOutbox()
        self.completion = RecordingCompletion()
        self.unit_of_work = CountingUnitOfWork()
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

    def token(self, event_id: UUID | None = None, key_version: int = 1) -> str:
        return self.signer.sign(event_id or self.event_id, key_version)

    def scan(
        self,
        *,
        user_id: UUID | None = None,
        token: str | None = None,
        join_and_check_in: bool = False,
    ) -> Any:
        use_case = SubmitScanUseCase(
            self.states,
            self.records,
            self.events,
            self.memberships,
            self.scanner_join,
            self.signer,
            self.outbox,
            session=None,  # type: ignore[arg-type]  # only handed to the scanner join double
            unit_of_work=self.unit_of_work,
            clock=lambda: self.now,
        )
        stored = asyncio.run(
            use_case.execute(
                user_id or self.user,
                self.event_id,
                SubmitScanCommand(token=token or self.token(), join_and_check_in=join_and_check_in),
                self.completion,
                scan_response_body,
            )
        )
        return stored.body

    def refused(self, code: str, **scan: Any) -> ApplicationError:
        with pytest.raises(ApplicationError) as raised:
            self.scan(**scan)
        assert raised.value.code == code
        assert self.completion.recorded == []
        assert self.unit_of_work.commits == 0
        return raised.value


def test_a_going_participant_is_checked_in_once_with_a_log_row_and_the_event() -> None:
    world = World()
    world.memberships.join(world.event_id, world.user)

    body = world.scan()

    assert body["result"] == "checked_in"
    assert body["record"]["methods"] == ["qr"]
    assert body["record"]["recorded_at"] == world.now.isoformat().replace("+00:00", "Z")
    [record] = world.records.records
    assert (record.user_id, record.methods, record.is_author) == (
        world.user,
        frozenset({AttendanceMethod.QR}),
        False,
    )
    [log] = world.records.logs
    assert (log.actor_id, log.actor_kind, log.action, log.method) == (
        world.user,
        CorrectionActorKind.PARTICIPANT,
        CorrectionAction.ADD,
        AttendanceMethod.QR,
    )
    [event] = world.outbox.events
    assert event.name == RECORD_CREATED
    assert event.payload == {
        "record_id": record.id,
        "event_id": world.event_id,
        "user_id": world.user,
        "methods": ["qr"],
        "is_author": False,
        "created_at": world.now,
    }
    assert world.states.locked == [world.event_id]
    assert world.completion.recorded == [(200, body)]
    assert world.unit_of_work.commits == 1
    assert world.scanner_join.checks == world.scanner_join.joins == []


def test_a_second_scan_is_already_recorded_and_writes_nothing() -> None:
    world = World()
    world.memberships.join(world.event_id, world.user)
    world.scan()
    world.completion.recorded.clear()

    body = world.scan()

    assert body["result"] == "already_recorded"
    assert len(world.records.records) == 1
    assert len(world.records.logs) == 1
    assert len(world.outbox.events) == 1


def test_a_check_off_record_gets_qr_merged_without_a_second_record_or_event() -> None:
    world = World()
    world.memberships.join(world.event_id, world.user)
    original = world.records.add(
        make_record(
            event_id=world.event_id,
            user_id=world.user,
            methods=frozenset({AttendanceMethod.CHECKOFF}),
            created_at=START + timedelta(minutes=5),
        )
    )
    world.now = START + timedelta(minutes=20)

    body = world.scan()

    assert body["result"] == "checked_in"
    assert body["record"]["methods"] == ["qr", "checkoff"]
    [record] = world.records.records
    assert record.id == original.id
    assert record.methods == {AttendanceMethod.QR, AttendanceMethod.CHECKOFF}
    assert [log.method for log in world.records.logs] == [AttendanceMethod.QR]
    assert world.outbox.events == []


def test_the_window_is_closed_on_both_ends_at_server_receipt() -> None:
    world = World(now=START - timedelta(hours=1))
    world.memberships.join(world.event_id, world.user)
    assert world.scan()["result"] == "checked_in"

    late = World(now=END + timedelta(hours=2))
    late.memberships.join(late.event_id, late.user)
    assert late.scan()["result"] == "checked_in"


def test_before_the_window_the_answer_carries_retry_at() -> None:
    world = World(now=START - timedelta(hours=1, seconds=1))
    world.memberships.join(world.event_id, world.user)

    error = world.refused("QR_CODE_NOT_YET_VALID")

    assert error.details == {"retry_at": START - timedelta(hours=1)}
    assert world.records.records == []


def test_after_the_window_the_code_has_expired() -> None:
    world = World(now=END + timedelta(hours=2, seconds=1))
    world.memberships.join(world.event_id, world.user)

    world.refused("QR_CODE_EXPIRED")


@pytest.mark.parametrize(
    "token",
    [
        "not-a-kezin-code-at-all",
        pytest.param(
            HmacQrTokenSigner("another-synthetic-secret-of-32-bytes!").sign(uuid4(), 1),
            id="signed-with-another-secret",
        ),
    ],
)
def test_a_malformed_or_foreign_signed_code_is_invalid(token: str) -> None:
    world = World()
    world.memberships.join(world.event_id, world.user)

    world.refused("QR_CODE_INVALID", token=token)


def test_a_code_of_a_stale_key_version_is_invalid() -> None:
    world = World()
    world.memberships.join(world.event_id, world.user)

    world.refused("QR_CODE_INVALID", token=world.token(key_version=2))


def test_a_code_of_another_event_is_refused_whatever_its_version() -> None:
    world = World()
    world.memberships.join(world.event_id, world.user)

    world.refused("QR_CODE_OTHER_EVENT", token=world.token(uuid4(), key_version=3))


def test_the_organizer_cannot_scan() -> None:
    world = World()

    world.refused("ORGANIZER_CANNOT_SCAN", user_id=world.organizer)

    assert world.states.locked == []


def test_a_missing_or_hidden_event_is_not_found() -> None:
    world = World()
    world.events.events.clear()
    world.refused("EVENT_NOT_FOUND")

    hidden = World()
    hidden.events.add(replace(hidden.event, state="hidden"))
    hidden.refused("EVENT_NOT_FOUND")


def test_a_cancelled_event_has_no_attendance() -> None:
    world = World()
    world.events.add(replace(world.event, state="cancelled"))

    world.refused("ATTENDANCE_NOT_AVAILABLE")


def test_a_completed_event_answers_that_the_code_has_expired() -> None:
    world = World(now=END + timedelta(hours=25))
    world.events.add(replace(world.event, state="completed"))
    world.memberships.join(world.event_id, world.user)

    world.refused("QR_CODE_EXPIRED")


def test_a_cancelled_or_missing_attendance_state_has_no_attendance() -> None:
    world = World()
    asyncio.run(world.states.set_cancelled(world.event_id, cancelled_at=world.now, now=world.now))
    world.refused("ATTENDANCE_NOT_AVAILABLE")

    missing = World()
    missing.states.rows.clear()
    missing.refused("ATTENDANCE_NOT_AVAILABLE")


def test_a_non_participant_learns_the_join_is_available_and_nothing_is_written() -> None:
    world = World()

    body = world.scan()

    assert body == {"result": "join_available", "record": None}
    assert world.scanner_join.checks == [(world.event_id, world.user)]
    assert world.scanner_join.joins == []
    assert world.records.records == [] and world.outbox.events == []
    assert world.completion.recorded == [(200, body)]
    assert world.unit_of_work.commits == 1


@pytest.mark.parametrize("refusal", list(ScannerJoinRefusal))
def test_a_refused_check_answers_the_reason(refusal: ScannerJoinRefusal) -> None:
    world = World()
    world.scanner_join.refusal = refusal

    world.refused(scan_join_refusal_code(refusal))

    assert world.records.records == []


def test_join_and_check_in_joins_through_participations_then_records_qr() -> None:
    world = World()

    body = world.scan(join_and_check_in=True)

    assert body["result"] == "joined_and_checked_in"
    assert body["record"]["methods"] == ["qr"]
    assert world.scanner_join.joins == [(world.event_id, world.user)]
    assert world.scanner_join.checks == []
    assert [event.name for event in world.outbox.events] == [RECORD_CREATED]
    assert world.unit_of_work.commits == 1


def test_a_refused_join_records_nothing_and_answers_the_reason() -> None:
    world = World()
    world.scanner_join.refusal = ScannerJoinRefusal.EVENT_FULL

    error = world.refused("EVENT_FULL", join_and_check_in=True)

    assert error.details == {}
    assert world.records.records == [] and world.outbox.events == []


def test_join_and_check_in_from_a_going_participant_is_a_plain_check_in() -> None:
    world = World()
    world.memberships.join(world.event_id, world.user)

    body = world.scan(join_and_check_in=True)

    assert body["result"] == "checked_in"
    assert world.scanner_join.joins == []


def test_a_record_with_qr_is_already_recorded_even_after_leaving() -> None:
    world = World()
    world.records.add(make_record(event_id=world.event_id, user_id=world.user))

    assert world.scan()["result"] == "already_recorded"
    assert world.scanner_join.checks == []


@pytest.mark.parametrize(
    ("refusal", "code"),
    [
        (ScannerJoinRefusal.EVENT_STARTED, "SCAN_JOIN_EVENT_STARTED"),
        (ScannerJoinRefusal.APPROVAL_ONLY, "SCAN_JOIN_APPROVAL_ONLY"),
        (ScannerJoinRefusal.RESTRICTION_NOT_MET, "EVENT_RESTRICTION_NOT_MET"),
        (ScannerJoinRefusal.GENDER_NOT_DECLARED, "GENDER_NOT_DECLARED"),
        (ScannerJoinRefusal.EVENT_FULL, "EVENT_FULL"),
        (ScannerJoinRefusal.PHONE_VERIFICATION_REQUIRED, "PHONE_VERIFICATION_REQUIRED"),
        (ScannerJoinRefusal.RISK_ACKNOWLEDGMENT_REQUIRED, "RISK_ACKNOWLEDGMENT_REQUIRED"),
        (ScannerJoinRefusal.JOIN_RIGHT_REQUIRED, "PRIVATE_EVENT_JOIN_RIGHT_REQUIRED"),
        (None, "EVENT_RESTRICTION_NOT_MET"),
    ],
)
def test_every_refusal_has_its_contract_code(refusal: ScannerJoinRefusal | None, code: str) -> None:
    assert scan_join_refusal_code(refusal) == code
