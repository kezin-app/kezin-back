"""CAP-9 through the real app, PostgreSQL and the audits service: the staff Attendance tab and
the correction after the window, whose record, log rows, recording status, outbox events and
audit entry commit together, and whose refusals and failing audit write leave nothing behind
(BRQ-13 S7, R13, A19-A22, AC15-AC17; BRQ-06 S3 step 2, R5, R6, A8, AC8). Events, participations
and the reports case lookup are doubles: `EventReader`, `EventMembershipReader`,
`OpenMattersReader`."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.attendance_records import RecordingStatus
from app.common.contracts.attendances_events import RECORDING_CORRECTED
from app.common.contracts.open_matters import OpenMatter
from app.core.dependencies import (
    get_audit_service,
    get_event_membership_reader,
    get_event_reader,
    get_open_matters_reader,
)
from app.core.outbox.models import OutboxEventModel
from app.modules.attendances.domain.events import RECORD_CREATED, RECORD_REMOVED
from app.modules.attendances.infrastructure.persistence.sqlalchemy_attendance_record_repository import (  # noqa: E501
    SqlAlchemyAttendanceRecordRepository,
)
from app.modules.attendances.infrastructure.persistence.sqlalchemy_event_state_repository import (
    SqlAlchemyAttendanceEventStateRepository,
)
from app.modules.attendances.infrastructure.persistence.sqlalchemy_models import (
    AttendanceCorrectionLogModel,
    AttendanceEventStateModel,
    AttendanceRecordModel,
)
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from tests.attendances.fakes import FakeEventReader, FakeMembershipReader, make_event_facts
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import auth_headers, run_db_operation

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC).replace(microsecond=0)
REASON = "The participant showed a photo from the meetup"


class Doubles:
    def __init__(self) -> None:
        self.events = FakeEventReader()
        self.memberships = FakeMembershipReader()
        self.cases: dict[UUID, list[UUID]] = {}

    async def get_open_matters(self, user_id: UUID) -> tuple[OpenMatter, ...]:
        return tuple(OpenMatter(c, "events", "event", ()) for c in self.cases.get(user_id, []))

    async def is_linked_case(self, user_id: UUID, case_id: UUID) -> bool:
        return case_id in self.cases.get(user_id, [])


@pytest.fixture
def doubles(integration_client: TestClient) -> Iterator[Doubles]:
    installed = Doubles()
    overrides = integration_client.app.dependency_overrides  # type: ignore[attr-defined]
    overrides[get_event_reader] = lambda: installed.events
    overrides[get_event_membership_reader] = lambda: installed.memberships
    overrides[get_open_matters_reader] = lambda: installed
    yield installed
    for dependency in (get_event_reader, get_event_membership_reader, get_open_matters_reader):
        overrides.pop(dependency, None)


class Stage:
    """An event that ended 25 hours ago (evaluated `not_recorded` unless told otherwise), its
    Organizer and going participants."""

    def __init__(
        self,
        client: TestClient,
        settings: Any,
        doubles: Doubles,
        *,
        ended_ago: timedelta = timedelta(hours=25),
        evaluated: bool = True,
    ) -> None:
        self.client = client
        self.settings = settings
        self.doubles = doubles
        self.organizer = new_user(client, settings).id
        start_at = NOW - ended_ago - timedelta(hours=2)
        self.event = doubles.events.add(
            make_event_facts(organizer_id=self.organizer, start_at=start_at)
        )
        _state(self.event_id, self.organizer, self.event.start_at, self.event.end_at, evaluated)

    @property
    def event_id(self) -> UUID:
        return self.event.event_id

    def going(self) -> UUID:
        user_id = new_user(self.client, self.settings).id
        self.doubles.memberships.join(self.event_id, user_id)
        return user_id

    def tab(self, headers: dict[str, str]) -> Any:
        return self.client.get(f"/v1/admin/events/{self.event_id}/attendance", headers=headers)

    def correct(self, headers: dict[str, str], action: str, user_id: UUID, **extra: Any) -> Any:
        return self.client.post(
            f"/v1/admin/events/{self.event_id}/attendance/corrections",
            headers=headers,
            json={"action": action, "user_id": str(user_id), "reason": REASON, **extra},
        )


@pytest.fixture
def stage(integration_client: TestClient, integration_settings: Any, doubles: Doubles) -> Stage:
    return Stage(integration_client, integration_settings, doubles)


def _staff(client: TestClient, role: str) -> tuple[Staff, dict[str, str]]:
    staff = Staff(role)
    response = staff.sign_in(client)
    assert response.status_code == 200, response.text
    return staff, auth_headers(response.json()["access_token"])


def _state(
    event_id: UUID, organizer_id: UUID, start_at: datetime, end_at: datetime, evaluated: bool
) -> None:
    async def write(session: AsyncSession) -> None:
        states = SqlAlchemyAttendanceEventStateRepository(session)
        await states.insert_if_absent(
            event_id=event_id,
            organizer_id=organizer_id,
            start_at=start_at,
            end_at=end_at,
            now=start_at,
        )
        if evaluated:
            await states.mark_evaluated(
                event_id,
                recording_status=RecordingStatus.NOT_RECORDED,
                confirmations_count=3,
                now=end_at + timedelta(hours=24),
            )
        await session.commit()

    run_db_operation(write)


def _record(event_id: UUID, user_id: UUID, methods: list[str], *, is_author: bool = False) -> None:
    async def write(session: AsyncSession) -> None:
        session.add(
            AttendanceRecordModel(
                event_id=event_id,
                user_id=user_id,
                is_author=is_author,
                methods=methods,
                created_at=NOW,
                created_by=user_id,
                updated_at=NOW,
            )
        )
        await session.commit()

    run_db_operation(write)


def _set_status(event_id: UUID, status: RecordingStatus) -> None:
    async def write(session: AsyncSession) -> None:
        state = await session.get(AttendanceEventStateModel, event_id)
        assert state is not None
        state.recording_status = status.value
        await session.commit()

    run_db_operation(write)


class Written:
    def __init__(self, event_id: UUID) -> None:
        async def read(session: AsyncSession) -> tuple[Any, ...]:
            records = (
                await session.scalars(
                    select(AttendanceRecordModel).where(AttendanceRecordModel.event_id == event_id)
                )
            ).all()
            logs = (
                await session.scalars(
                    select(AttendanceCorrectionLogModel)
                    .where(AttendanceCorrectionLogModel.event_id == event_id)
                    .order_by(
                        AttendanceCorrectionLogModel.created_at,
                        AttendanceCorrectionLogModel.method,
                    )
                )
            ).all()
            events = (
                await session.scalars(
                    select(OutboxEventModel)
                    .where(OutboxEventModel.aggregate_id == event_id)
                    .order_by(OutboxEventModel.aggregate_seq)
                )
            ).all()
            state = await session.get(AttendanceEventStateModel, event_id)
            assert state is not None
            return list(records), list(logs), list(events), state.recording_status

        self.records, self.logs, self.events, self.status = run_db_operation(read)


def _audits(object_ids: list[UUID]) -> list[AuditActionEntryModel]:
    async def read(session: AsyncSession) -> list[AuditActionEntryModel]:
        rows = await session.scalars(
            select(AuditActionEntryModel)
            .where(AuditActionEntryModel.object_id.in_(object_ids))
            .order_by(AuditActionEntryModel.seq)
        )
        return list(rows)

    return run_db_operation(read)


def test_the_repositories_read_the_log_store_the_status_and_skip_a_removed_record() -> None:
    event_id, organizer, guest = uuid4(), uuid4(), uuid4()
    _state(event_id, organizer, NOW, NOW + timedelta(hours=2), evaluated=False)
    _record(event_id, guest, ["qr"])

    async def act(session: AsyncSession) -> tuple[Any, ...]:
        records = SqlAlchemyAttendanceRecordRepository(session)
        states = SqlAlchemyAttendanceEventStateRepository(session)
        held = await records.get_active(event_id, guest)
        assert held is not None
        first = await records.remove_record(held.id, now=NOW)
        second = await records.remove_record(held.id, now=NOW)
        await states.get(event_id, for_update=True)
        await states.set_recording_status(
            event_id, recording_status=RecordingStatus.RECORDED, now=NOW
        )
        state = await states.get(event_id)
        logs = await records.list_correction_logs(event_id)
        await session.commit()
        return first, second, state, logs

    first, second, state, logs = run_db_operation(act)

    assert first is not None and first.removed_at == NOW
    assert second is None
    assert state is not None and state.recording_status is RecordingStatus.RECORDED
    assert logs == []


def test_a_moderator_adds_a_record_and_everything_commits_together(
    stage: Stage, integration_client: TestClient
) -> None:
    staff, headers = _staff(integration_client, "moderator")
    ann = stage.going()
    case_id = uuid4()
    stage.doubles.cases[ann] = [case_id]

    response = stage.correct(headers, "add", ann, case_id=str(case_id))

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminAttendanceResponse")
    assert (body["recording_status"], body["participant_records_count"], body["editable"]) == (
        "recorded",
        1,
        True,
    )
    (row,) = body["participants"]
    assert row["record"]["methods"] == ["moderator"]
    assert row["record"]["created_by_kind"] == "moderator"
    assert row["record"]["created_by"]["user_id"] == str(staff.user_id)
    (correction,) = row["corrections"]
    assert (correction["action"], correction["actor_kind"], correction["reason"]) == (
        "add",
        "moderator",
        REASON,
    )
    assert correction["case_id"] == str(case_id)
    written = Written(stage.event_id)
    (record,) = written.records
    assert (record.methods, record.created_by) == (["moderator"], staff.user_id)
    (log,) = written.logs
    assert (log.actor_kind, log.actor_id, log.reason, log.case_id) == (
        "moderator",
        staff.user_id,
        REASON,
        case_id,
    )
    assert [event.name for event in written.events] == [RECORD_CREATED, RECORDING_CORRECTED]
    assert written.events[0].payload["methods"] == ["moderator"]
    assert written.events[1].payload["recording_status"] == "recorded"
    assert written.events[1].payload["confirmations_count"] == 3
    assert written.status == "recorded"
    (audit,) = _audits([record.id])
    assert (audit.action, audit.reason, audit.case_id, audit.actor_id) == (
        "attendances.record.added",
        REASON,
        case_id,
        staff.user_id,
    )


def test_removing_the_last_record_makes_the_event_not_recorded(
    stage: Stage, integration_client: TestClient
) -> None:
    _, headers = _staff(integration_client, "admin")
    ann = stage.going()
    _record(stage.event_id, ann, ["qr", "checkoff"])
    _record(stage.event_id, stage.organizer, ["author"], is_author=True)
    _set_status(stage.event_id, RecordingStatus.RECORDED)

    response = stage.correct(headers, "remove", ann)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminAttendanceResponse")
    assert body["recording_status"] == "not_recorded"
    assert body["author"]["record"]["methods"] == ["author"]
    assert body["author"]["record"]["created_by_kind"] == "system"
    written = Written(stage.event_id)
    assert [(log.action, log.method) for log in written.logs] == [
        ("remove", "checkoff"),
        ("remove", "qr"),
    ]
    assert [event.name for event in written.events] == [RECORD_REMOVED, RECORDING_CORRECTED]
    assert written.events[0].payload["actor_kind"] == "staff"
    assert written.events[1].payload["participant_user_ids"] == []
    assert written.status == "not_recorded"
    removed = next(r for r in written.records if r.user_id == ann)
    assert [a.action for a in _audits([removed.id])] == ["attendances.record.removed"]


def test_a_second_removal_of_the_same_record_is_not_found(
    stage: Stage, integration_client: TestClient
) -> None:
    _, headers = _staff(integration_client, "moderator")
    ann = stage.going()
    _record(stage.event_id, ann, ["qr"])
    assert stage.correct(headers, "remove", ann).status_code == 200

    response = stage.correct(headers, "remove", ann)

    assert_error_response(response, status=404, error_code="ATTENDANCE_RECORD_NOT_FOUND")
    assert len(Written(stage.event_id).logs) == 1


@pytest.mark.parametrize(
    ("change", "status", "code"),
    [
        ({"reason": "abc"}, 422, "ATTENDANCE_CORRECTION_REASON_REQUIRED"),
        ({"reason": None}, 422, "ATTENDANCE_CORRECTION_REASON_REQUIRED"),
        ({"case_id": "00000000-0000-0000-0000-00000000000c"}, 422, "ADMIN_CASE_LINK_INVALID"),
        ({"user": "organizer"}, 409, "ATTENDANCE_AUTHOR_RECORD_LOCKED"),
        ({"user": "stranger"}, 422, "ATTENDANCE_USER_NOT_PARTICIPANT"),
        ({"user": "recorded", "action": "add"}, 409, "ATTENDANCE_RECORD_ALREADY_EXISTS"),
        ({"action": "remove"}, 404, "ATTENDANCE_RECORD_NOT_FOUND"),
    ],
)
def test_refusals_leave_nothing_behind(
    stage: Stage,
    integration_client: TestClient,
    change: dict[str, Any],
    status: int,
    code: str,
) -> None:
    _, headers = _staff(integration_client, "moderator")
    ann = stage.going()
    recorded = stage.going()
    _record(stage.event_id, recorded, ["qr"])
    users = {"organizer": stage.organizer, "stranger": uuid4(), "recorded": recorded}
    user_id = users.get(change.pop("user", ""), ann)
    action = change.pop("action", "add")

    response = stage.correct(headers, action, user_id, **change)

    assert_error_response(response, status=status, error_code=code)
    written = Written(stage.event_id)
    assert (written.logs, written.events, written.status) == ([], [], "not_recorded")
    assert [r.user_id for r in written.records] == [recorded]


def test_a_correction_inside_the_window_is_refused(
    integration_client: TestClient, integration_settings: Any, doubles: Doubles
) -> None:
    _, headers = _staff(integration_client, "moderator")
    inside = Stage(
        integration_client,
        integration_settings,
        doubles,
        ended_ago=timedelta(hours=23),
        evaluated=False,
    )
    ann = inside.going()

    response = inside.correct(headers, "add", ann)

    assert_error_response(response, status=409, error_code="ATTENDANCE_CORRECTION_WINDOW_OPEN")
    tab = inside.tab(headers)
    assert tab.status_code == 200, tab.text
    assert (tab.json()["editable"], tab.json()["read_only_reason"]) == (False, "inside_window")


class _FailingAuditService:
    async def record_action(self, session: AsyncSession, entry: Any) -> UUID:
        raise RuntimeError("synthetic audit insert failure")

    async def record_access(self, session: AsyncSession, entry: Any) -> UUID:
        raise RuntimeError("synthetic audit insert failure")


def test_a_failing_audit_write_rolls_the_whole_correction_back(
    stage: Stage, integration_client: TestClient
) -> None:
    _, headers = _staff(integration_client, "moderator")
    ann = stage.going()
    overrides = integration_client.app.dependency_overrides  # type: ignore[attr-defined]
    overrides[get_audit_service] = _FailingAuditService
    try:
        response = stage.correct(headers, "add", ann)
    finally:
        overrides.pop(get_audit_service, None)

    assert response.status_code == 500
    written = Written(stage.event_id)
    assert (written.records, written.logs, written.events, written.status) == (
        [],
        [],
        [],
        "not_recorded",
    )


def test_support_reads_the_tab_but_cannot_correct(
    stage: Stage, integration_client: TestClient
) -> None:
    _, headers = _staff(integration_client, "support")
    ann = stage.going()
    _record(stage.event_id, ann, ["qr"])

    tab = stage.tab(headers)
    refused = stage.correct(headers, "remove", ann)

    assert tab.status_code == 200, tab.text
    body = tab.json()
    assert_matches_contract_schema(body, "AdminAttendanceResponse")
    assert (body["editable"], body["read_only_reason"]) == (False, "role_read_only")
    assert body["author"]["locked"] is True
    assert body["author"]["record"] is None
    (row,) = body["participants"]
    assert row["person"]["user_id"] == str(ann)
    assert row["record"]["methods"] == ["qr"]
    assert row["record"]["created_by_kind"] == "participant"
    assert_error_response(refused, status=403, error_code="FORBIDDEN")


def test_a_cancelled_or_unknown_event_has_no_tab(
    stage: Stage, integration_client: TestClient
) -> None:
    _, headers = _staff(integration_client, "moderator")
    stage.doubles.events.add(replace(stage.event, state="cancelled", cancelled_at=NOW))

    cancelled = stage.tab(headers)
    unknown = integration_client.get(f"/v1/admin/events/{uuid4()}/attendance", headers=headers)

    assert_error_response(cancelled, status=409, error_code="ATTENDANCE_NOT_AVAILABLE")
    assert_error_response(unknown, status=404, error_code="EVENT_NOT_FOUND")


def test_an_app_token_is_refused(stage: Stage, integration_client: TestClient) -> None:
    user = new_user(integration_client, stage.settings)

    response = stage.tab(headers_for(user))

    assert_error_response(response, status=403, error_code="FORBIDDEN")


def test_a_merged_record_shows_its_first_creator_and_its_history_in_order(
    stage: Stage, integration_client: TestClient
) -> None:
    """A participant scanned, the Organizer ticked later (a merge), then staff removed it: the
    tab reads the real log order, and one removal lists its methods in method order."""
    _, headers = _staff(integration_client, "super_admin")
    ann = stage.going()
    _record(stage.event_id, ann, ["qr", "checkoff"])
    record = Written(stage.event_id).records[0]

    async def write(session: AsyncSession) -> None:
        for minutes, method, actor, kind in (
            (5, "qr", ann, "participant"),
            (50, "checkoff", stage.organizer, "organizer"),
        ):
            session.add(
                AttendanceCorrectionLogModel(
                    record_id=record.id,
                    event_id=stage.event_id,
                    user_id=ann,
                    actor_id=actor,
                    actor_kind=kind,
                    action="add",
                    method=method,
                    created_at=stage.event.start_at + timedelta(minutes=minutes),
                )
            )
        await session.commit()

    run_db_operation(write)
    before = stage.tab(headers)
    removed = stage.correct(headers, "remove", ann)

    assert before.status_code == 200, before.text
    (row,) = before.json()["participants"]
    assert row["record"]["created_by_kind"] == "participant"
    assert before.json()["editable"] is True
    assert removed.status_code == 200, removed.text
    (row,) = removed.json()["participants"]
    assert [(c["action"], c["method"]) for c in row["corrections"]] == [
        ("add", "qr"),
        ("add", "checkoff"),
        ("remove", "qr"),
        ("remove", "checkoff"),
    ]
