"""CAP-5 `attendances_submit_scan` through the real app and PostgreSQL: the record, its log row
and `attendances.record.created` commit together; the offline replay goes through the common
idempotency mechanism (BRQ-06 A5, AC4); the scanner join runs in the scan's transaction and a
refusal after its writes rolls everything back (BRQ-05 A13, AC16). Events and participations are
doubles: `EventReader`, `EventMembershipReader` and `ScannerJoinService`."""

import asyncio
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.event_facts import EventFacts
from app.common.contracts.scanner_join import ScannerJoinRefusal
from app.common.idempotency.models import IdempotencyKeyModel
from app.core.dependencies import (
    get_event_membership_reader,
    get_event_reader,
    get_scanner_join_service,
)
from app.core.outbox.models import OutboxEventModel
from app.modules.attendances.domain.enums import AttendanceMethod
from app.modules.attendances.domain.events import RECORD_CREATED
from app.modules.attendances.infrastructure.integrations.hmac_qr_token_signer import (
    HmacQrTokenSigner,
)
from app.modules.attendances.infrastructure.persistence.sqlalchemy_attendance_record_repository import (  # noqa: E501
    SqlAlchemyAttendanceRecordRepository,
)
from app.modules.attendances.infrastructure.persistence.sqlalchemy_event_state_repository import (
    SqlAlchemyAttendanceEventStateRepository,
)
from app.modules.attendances.infrastructure.persistence.sqlalchemy_models import (
    AttendanceCorrectionLogModel,
    AttendanceRecordModel,
)
from tests.attendances.fakes import (
    FakeEventReader,
    FakeMembershipReader,
    FakeScannerJoinService,
    make_event_facts,
)
from tests.contract_bodies import assert_matches_contract_schema
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import AuthenticatedUser, run_db_operation

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC).replace(microsecond=0)
GATE_TIMEOUT_SECONDS = 10


class Doubles:
    def __init__(self) -> None:
        self.events = FakeEventReader()
        self.memberships = FakeMembershipReader()
        self.scanner_join = FakeScannerJoinService()


@pytest.fixture
def doubles(integration_client: TestClient) -> Iterator[Doubles]:
    installed = Doubles()
    overrides = integration_client.app.dependency_overrides  # type: ignore[attr-defined]
    overrides[get_event_reader] = lambda: installed.events
    overrides[get_event_membership_reader] = lambda: installed.memberships
    overrides[get_scanner_join_service] = lambda: installed.scanner_join
    yield installed
    for dependency in (get_event_reader, get_event_membership_reader, get_scanner_join_service):
        overrides.pop(dependency, None)


class Scan:
    def __init__(self, client: TestClient, settings: Any, doubles: Doubles) -> None:
        self.client = client
        self.doubles = doubles
        self.signer = HmacQrTokenSigner(settings.attendance_qr_secret)
        self.organizer = new_user(client, settings)
        self.user = new_user(client, settings)
        self.event = _published(doubles, self.organizer.id, NOW + timedelta(minutes=30))

    def token(self) -> str:
        return self.signer.sign(self.event.event_id, 1)

    def post(
        self,
        key: UUID,
        *,
        user: AuthenticatedUser | None = None,
        join_and_check_in: bool = False,
        token: str | None = None,
    ) -> Any:
        return self.client.post(
            f"/v1/events/{self.event.event_id}/attendance/scans",
            headers={**headers_for(user or self.user), "Idempotency-Key": str(key)},
            json={"token": token or self.token(), "join_and_check_in": join_and_check_in},
        )


@pytest.fixture
def scan(integration_client: TestClient, integration_settings: Any, doubles: Doubles) -> Scan:
    return Scan(integration_client, integration_settings, doubles)


def _published(doubles: Doubles, organizer_id: UUID, start_at: datetime) -> EventFacts:
    event = doubles.events.add(make_event_facts(organizer_id=organizer_id, start_at=start_at))

    async def write(session: AsyncSession) -> None:
        await SqlAlchemyAttendanceEventStateRepository(session).insert_if_absent(
            event_id=event.event_id,
            organizer_id=organizer_id,
            start_at=event.start_at,
            end_at=event.end_at,
            now=NOW,
        )
        await session.commit()

    run_db_operation(write)
    return event


class Written:
    def __init__(self, records: list[Any], logs: int, events: list[Any], key_state: Any) -> None:
        self.records = records
        self.logs = logs
        self.events = events
        self.key_state = key_state


def _written(event_id: UUID, user_id: UUID, key: UUID) -> Written:
    async def read(session: AsyncSession) -> Written:
        records = list(
            (
                await session.scalars(
                    select(AttendanceRecordModel).where(AttendanceRecordModel.event_id == event_id)
                )
            ).all()
        )
        logs = await session.scalar(
            select(func.count())
            .select_from(AttendanceCorrectionLogModel)
            .where(AttendanceCorrectionLogModel.event_id == event_id)
        )
        events = list(
            (
                await session.scalars(
                    select(OutboxEventModel).where(OutboxEventModel.aggregate_id == event_id)
                )
            ).all()
        )
        key_state = await session.scalar(
            select(IdempotencyKeyModel.state).where(
                IdempotencyKeyModel.scope == "attendances_submit_scan",
                IdempotencyKeyModel.principal_id == user_id,
                IdempotencyKeyModel.key == key,
            )
        )
        return Written(records, int(logs or 0), events, key_state)

    return run_db_operation(read)


def _assert_code(response: Any, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    body: dict[str, Any] = response.json()
    assert body["details"]["error_code"] == code
    return body


def test_a_participant_checks_in_and_the_record_log_and_event_commit_together(
    scan: Scan,
) -> None:
    scan.doubles.memberships.join(scan.event.event_id, scan.user.id)
    key = uuid4()

    response = scan.post(key)

    assert response.status_code == 200, response.text
    body = response.json()
    # `tests/contract_bodies.py` does not support `uniqueItems` (record.methods): keys by hand.
    assert set(body) == {"result", "record"}
    assert set(body["record"]) == {"methods", "recorded_at"}
    assert body["result"] == "checked_in"
    assert body["record"]["methods"] == ["qr"]
    written = _written(scan.event.event_id, scan.user.id, key)
    [record] = written.records
    assert (record.user_id, record.methods, record.is_author, record.created_by) == (
        scan.user.id,
        ["qr"],
        False,
        scan.user.id,
    )
    assert written.logs == 1
    [event] = written.events
    assert event.name == RECORD_CREATED
    assert event.payload["record_id"] == str(record.id)
    assert event.payload["methods"] == ["qr"]
    assert event.payload["is_author"] is False
    assert written.key_state == "completed"
    assert scan.token() not in response.text


def test_a_replay_with_the_same_key_returns_the_first_result_and_creates_nothing(
    scan: Scan,
) -> None:
    scan.doubles.memberships.join(scan.event.event_id, scan.user.id)
    key = uuid4()
    first = scan.post(key)

    replay = scan.post(key)

    assert replay.status_code == 200
    assert replay.json() == first.json()
    assert replay.json()["result"] == "checked_in"
    written = _written(scan.event.event_id, scan.user.id, key)
    assert len(written.records) == 1
    assert written.logs == 1
    assert len(written.events) == 1


def test_another_key_for_the_same_person_is_already_recorded(scan: Scan) -> None:
    scan.doubles.memberships.join(scan.event.event_id, scan.user.id)
    scan.post(uuid4())

    again = scan.post(uuid4())

    assert again.status_code == 200
    assert again.json()["result"] == "already_recorded"
    assert len(_written(scan.event.event_id, scan.user.id, uuid4()).records) == 1


def test_the_same_key_with_another_body_is_rejected(scan: Scan) -> None:
    scan.doubles.memberships.join(scan.event.event_id, scan.user.id)
    key = uuid4()
    scan.post(key)

    reused = scan.post(key, join_and_check_in=True)

    _assert_code(reused, 409, "IDEMPOTENCY_KEY_REUSED")
    assert len(_written(scan.event.event_id, scan.user.id, key).records) == 1


def test_a_concurrent_duplicate_is_in_progress_while_the_first_scan_runs(scan: Scan) -> None:
    entered, release = threading.Event(), threading.Event()

    async def hold(session: AsyncSession) -> None:
        entered.set()
        await asyncio.to_thread(release.wait, GATE_TIMEOUT_SECONDS)

    scan.doubles.scanner_join.on_join = hold
    key = uuid4()

    with ThreadPoolExecutor(max_workers=1) as executor:
        first_call = executor.submit(scan.post, key, join_and_check_in=True)
        try:
            assert entered.wait(GATE_TIMEOUT_SECONDS)
            duplicate = scan.post(key, join_and_check_in=True)
        finally:
            release.set()
        first = first_call.result(timeout=GATE_TIMEOUT_SECONDS)

    _assert_code(duplicate, 409, "IDEMPOTENCY_KEY_IN_PROGRESS")
    assert first.status_code == 200, first.text
    assert first.json()["result"] == "joined_and_checked_in"
    assert len(scan.doubles.scanner_join.joins) == 1
    assert len(_written(scan.event.event_id, scan.user.id, key).records) == 1


def test_join_and_check_in_writes_the_join_and_the_record_in_one_transaction(
    scan: Scan,
) -> None:
    other = uuid4()

    async def join(session: AsyncSession) -> None:
        # Stands for participations' participation row: any write on the scan's session.
        await SqlAlchemyAttendanceRecordRepository(session).insert_record(
            event_id=scan.event.event_id,
            user_id=other,
            method=AttendanceMethod.CHECKOFF,
            created_by=scan.organizer.id,
            now=NOW,
        )

    scan.doubles.scanner_join.on_join = join
    key = uuid4()

    response = scan.post(key, join_and_check_in=True)

    assert response.status_code == 200, response.text
    assert response.json()["result"] == "joined_and_checked_in"
    written = _written(scan.event.event_id, scan.user.id, key)
    assert {record.user_id for record in written.records} == {scan.user.id, other}


def test_a_join_refused_after_writing_rolls_back_everything_and_frees_the_key(
    scan: Scan,
) -> None:
    other = uuid4()

    async def write_then_refuse(session: AsyncSession) -> None:
        await SqlAlchemyAttendanceRecordRepository(session).insert_record(
            event_id=scan.event.event_id,
            user_id=other,
            method=AttendanceMethod.CHECKOFF,
            created_by=scan.organizer.id,
            now=NOW,
        )

    scan.doubles.scanner_join.on_join = write_then_refuse
    scan.doubles.scanner_join.refusal = ScannerJoinRefusal.EVENT_FULL
    key = uuid4()

    response = scan.post(key, join_and_check_in=True)

    body = _assert_code(response, 409, "EVENT_FULL")
    assert "offer" not in body["details"]
    written = _written(scan.event.event_id, scan.user.id, key)
    assert written.records == [] and written.logs == 0 and written.events == []
    assert written.key_state is None

    scan.doubles.scanner_join.refusal = None
    scan.doubles.scanner_join.on_join = None
    retried = scan.post(key, join_and_check_in=True)

    assert retried.status_code == 200, retried.text
    assert retried.json()["result"] == "joined_and_checked_in"


def test_a_non_participant_gets_join_available_and_nothing_is_written(scan: Scan) -> None:
    key = uuid4()

    response = scan.post(key)

    assert response.status_code == 200, response.text
    assert response.json() == {"result": "join_available", "record": None}
    assert_matches_contract_schema(response.json(), "AttendanceScanResponse")
    written = _written(scan.event.event_id, scan.user.id, key)
    assert written.records == [] and written.events == []
    assert written.key_state == "completed"


@pytest.mark.parametrize(
    ("refusal", "status", "code"),
    [
        (ScannerJoinRefusal.EVENT_STARTED, 409, "SCAN_JOIN_EVENT_STARTED"),
        (ScannerJoinRefusal.APPROVAL_ONLY, 409, "SCAN_JOIN_APPROVAL_ONLY"),
        (ScannerJoinRefusal.RESTRICTION_NOT_MET, 403, "EVENT_RESTRICTION_NOT_MET"),
        (ScannerJoinRefusal.GENDER_NOT_DECLARED, 409, "GENDER_NOT_DECLARED"),
        (ScannerJoinRefusal.EVENT_FULL, 409, "EVENT_FULL"),
        (ScannerJoinRefusal.PHONE_VERIFICATION_REQUIRED, 403, "PHONE_VERIFICATION_REQUIRED"),
        (ScannerJoinRefusal.RISK_ACKNOWLEDGMENT_REQUIRED, 403, "RISK_ACKNOWLEDGMENT_REQUIRED"),
    ],
)
def test_every_join_refusal_answers_its_registered_status(
    scan: Scan, refusal: ScannerJoinRefusal, status: int, code: str
) -> None:
    scan.doubles.scanner_join.refusal = refusal

    _assert_code(scan.post(uuid4()), status, code)


def test_token_window_and_organizer_refusals(scan: Scan) -> None:
    scan.doubles.memberships.join(scan.event.event_id, scan.user.id)

    _assert_code(scan.post(uuid4(), token="not-a-kezin-code-at-all"), 422, "QR_CODE_INVALID")
    _assert_code(scan.post(uuid4(), token=scan.signer.sign(uuid4(), 1)), 409, "QR_CODE_OTHER_EVENT")
    _assert_code(scan.post(uuid4(), user=scan.organizer), 409, "ORGANIZER_CANNOT_SCAN")

    early = _published(scan.doubles, scan.organizer.id, NOW + timedelta(hours=2))
    response = scan.client.post(
        f"/v1/events/{early.event_id}/attendance/scans",
        headers={**headers_for(scan.user), "Idempotency-Key": str(uuid4())},
        json={"token": scan.signer.sign(early.event_id, 1), "join_and_check_in": False},
    )
    body = _assert_code(response, 409, "QR_CODE_NOT_YET_VALID")
    retry_at = datetime.fromisoformat(body["details"]["retry_at"].replace("Z", "+00:00"))
    assert retry_at == early.start_at - timedelta(hours=1)


def test_a_location_field_is_refused(scan: Scan) -> None:
    response = scan.client.post(
        f"/v1/events/{scan.event.event_id}/attendance/scans",
        headers={**headers_for(scan.user), "Idempotency-Key": str(uuid4())},
        json={"token": scan.token(), "join_and_check_in": False, "lat": 43.2, "lng": 76.9},
    )

    _assert_code(response, 422, "VALIDATION_FAILED")


def test_the_repository_inserts_once_and_merges_a_method_without_duplicates() -> None:
    event_id, user_id = uuid4(), uuid4()

    async def write(session: AsyncSession) -> tuple[Any, Any, Any, Any]:
        records = SqlAlchemyAttendanceRecordRepository(session)
        first = await records.insert_record(
            event_id=event_id,
            user_id=user_id,
            method=AttendanceMethod.CHECKOFF,
            created_by=user_id,
            now=NOW,
        )
        second = await records.insert_record(
            event_id=event_id,
            user_id=user_id,
            method=AttendanceMethod.QR,
            created_by=user_id,
            now=NOW,
        )
        assert first is not None
        merged = await records.add_method(first.id, method=AttendanceMethod.QR, now=NOW)
        again = await records.add_method(first.id, method=AttendanceMethod.QR, now=NOW)
        await session.commit()
        return first, second, merged, again

    first, second, merged, again = run_db_operation(write)

    assert first.methods == {AttendanceMethod.CHECKOFF}
    assert (first.created_by, first.is_author) == (user_id, False)
    assert second is None
    assert merged.methods == again.methods == {AttendanceMethod.CHECKOFF, AttendanceMethod.QR}
    assert merged.id == first.id


def test_a_scan_merges_qr_into_a_check_off_record_and_answers_both_methods(scan: Scan) -> None:
    scan.doubles.memberships.join(scan.event.event_id, scan.user.id)

    async def check_off(session: AsyncSession) -> None:
        await SqlAlchemyAttendanceRecordRepository(session).insert_record(
            event_id=scan.event.event_id,
            user_id=scan.user.id,
            method=AttendanceMethod.CHECKOFF,
            created_by=scan.organizer.id,
            now=NOW,
        )
        await session.commit()

    run_db_operation(check_off)
    key = uuid4()

    response = scan.post(key)

    assert response.status_code == 200, response.text
    assert response.json()["result"] == "checked_in"
    assert response.json()["record"]["methods"] == ["qr", "checkoff"]
    assert scan.post(key).json() == response.json()
    written = _written(scan.event.event_id, scan.user.id, key)
    [record] = written.records
    assert sorted(record.methods) == ["checkoff", "qr"]
    assert written.events == []


def test_join_and_check_in_is_required(scan: Scan) -> None:
    response = scan.client.post(
        f"/v1/events/{scan.event.event_id}/attendance/scans",
        headers={**headers_for(scan.user), "Idempotency-Key": str(uuid4())},
        json={"token": scan.token()},
    )

    _assert_code(response, 422, "VALIDATION_FAILED")
