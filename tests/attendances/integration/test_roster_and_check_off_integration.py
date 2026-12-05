"""CAP-6 «Кто был» through the real app and PostgreSQL: `attendances_list_roster` with the real
`PersonReader` and the shared list query fields, `attendances_submit_check_off` with its records,
immutable log rows and `attendances.record.created` / `record.removed` committed together, and
the record repository methods the two use (BRQ-06 S2 steps 1-2, S3 step 1, A3, A7, R3, R4, R11,
AC3, AC5, AC6, AC7, AC13, AC14). Events and participations are doubles: `EventReader` and
`EventMembershipReader`."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.event_facts import EventFacts
from app.core.dependencies import get_event_membership_reader, get_event_reader
from app.core.outbox.models import OutboxEventModel
from app.modules.attendances.domain.enums import AttendanceMethod
from app.modules.attendances.domain.events import RECORD_CREATED, RECORD_REMOVED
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
from tests.attendances.fakes import FakeEventReader, FakeMembershipReader, make_event_facts
from tests.contract_bodies import assert_matches_contract_schema
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import AuthenticatedUser, run_db_operation

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC).replace(microsecond=0)


class Doubles:
    def __init__(self) -> None:
        self.events = FakeEventReader()
        self.memberships = FakeMembershipReader()


@pytest.fixture
def doubles(integration_client: TestClient) -> Iterator[Doubles]:
    installed = Doubles()
    overrides = integration_client.app.dependency_overrides  # type: ignore[attr-defined]
    overrides[get_event_reader] = lambda: installed.events
    overrides[get_event_membership_reader] = lambda: installed.memberships
    yield installed
    overrides.pop(get_event_reader, None)
    overrides.pop(get_event_membership_reader, None)


class Stage:
    """An event that started 30 minutes ago, its Organizer and named going participants."""

    def __init__(
        self,
        client: TestClient,
        settings: Any,
        doubles: Doubles,
        start_at: datetime = NOW - timedelta(minutes=30),
    ) -> None:
        self.client = client
        self.settings = settings
        self.doubles = doubles
        self.organizer = self.user("Zarina")
        self.event = _published(doubles, self.organizer.id, start_at)

    @property
    def event_id(self) -> UUID:
        return self.event.event_id

    def user(self, display_name: str) -> AuthenticatedUser:
        user = new_user(self.client, self.settings)
        _rename(user.id, display_name)
        return user

    def going(self, display_name: str) -> AuthenticatedUser:
        user = self.user(display_name)
        self.doubles.memberships.join(self.event_id, user.id)
        return user

    def roster(self, *, user: AuthenticatedUser | None = None, **params: Any) -> Any:
        return self.client.get(
            f"/v1/events/{self.event_id}/attendance/roster",
            headers=headers_for(user or self.organizer),
            params=params,
        )

    def check_off(
        self,
        mark: list[UUID] | None = None,
        unmark: list[UUID] | None = None,
        **extra: Any,
    ) -> Any:
        return self.client.post(
            f"/v1/events/{self.event_id}/attendance/check-off",
            headers=headers_for(self.organizer),
            json={
                "mark_user_ids": [str(i) for i in mark or []],
                "unmark_user_ids": [str(i) for i in unmark or []],
                **extra,
            },
        )


@pytest.fixture
def stage(integration_client: TestClient, integration_settings: Any, doubles: Doubles) -> Stage:
    return Stage(integration_client, integration_settings, doubles)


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


def _rename(user_id: UUID, display_name: str) -> None:
    async def write(session: AsyncSession) -> None:
        await session.execute(
            text("UPDATE users SET display_name = :name WHERE id = :id"),
            {"name": display_name, "id": user_id},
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


class Written:
    def __init__(self, records: list[Any], logs: list[Any], events: list[Any]) -> None:
        self.records = records
        self.logs = logs
        self.events = events

    def active(self, user_id: UUID) -> Any:
        return next(
            (r for r in self.records if r.user_id == user_id and r.removed_at is None), None
        )


def _written(event_id: UUID) -> Written:
    async def read(session: AsyncSession) -> Written:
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
                    AttendanceCorrectionLogModel.created_at, AttendanceCorrectionLogModel.method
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
        return Written(list(records), list(logs), list(events))

    return run_db_operation(read)


def _assert_code(response: Any, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert response.json()["details"]["error_code"] == code


def _ids(response: Any) -> list[UUID]:
    assert response.status_code == 200, response.text
    return [UUID(item["person"]["user_id"]) for item in response.json()["items"]]


# --- repository ---------------------------------------------------------------------------


def test_the_record_repository_lists_removes_and_inserts_with_the_actor() -> None:
    event_id, organizer, guest, other = uuid4(), uuid4(), uuid4(), uuid4()
    _record(event_id, organizer, ["author"], is_author=True)
    _record(event_id, guest, ["qr"])
    _record(uuid4(), guest, ["qr"])

    async def act(session: AsyncSession) -> tuple[Any, ...]:
        records = SqlAlchemyAttendanceRecordRepository(session)
        before = await records.list_active(event_id)
        held = await records.get_active(event_id, guest)
        assert held is not None
        removed = await records.remove_record(held.id, now=NOW)
        created = await records.insert_record(
            event_id=event_id,
            user_id=other,
            method=AttendanceMethod.CHECKOFF,
            created_by=organizer,
            now=NOW,
        )
        again = await records.insert_record(
            event_id=event_id,
            user_id=guest,
            method=AttendanceMethod.CHECKOFF,
            created_by=organizer,
            now=NOW,
        )
        after = await records.list_active(event_id)
        await session.commit()
        return before, held, removed, created, again, after

    before, held, removed, created, again, after = run_db_operation(act)

    assert [r.user_id for r in before] == sorted([organizer, guest])
    assert (removed.id, removed.removed_at, removed.methods) == (held.id, NOW, held.methods)
    assert created is not None and created.created_by == organizer
    assert again is not None and again.id != held.id  # a removed person gets a new row
    assert {r.user_id for r in after} == {organizer, other, guest}
    assert all(r.removed_at is None for r in after)


# --- roster -------------------------------------------------------------------------------


def test_the_roster_lists_the_organizer_first_then_going_participants_by_display_name(
    stage: Stage,
) -> None:
    _record(stage.event_id, stage.organizer.id, ["author"], is_author=True)
    bolat = stage.going("bolat")
    aru = stage.going("Aru")
    stage.user("Waitlisted Dana")  # not going: never listed
    _record(stage.event_id, bolat.id, ["qr"])

    response = stage.roster()

    assert _ids(response) == [stage.organizer.id, aru.id, bolat.id]
    body = response.json()
    # `tests/contract_bodies.py` does not support `uniqueItems` (methods): the page meta by
    # schema, the rows by hand.
    assert_matches_contract_schema(body["pagination"], "PaginationMeta")
    organizer, first, second = body["items"]
    assert set(organizer) == {"person", "is_organizer", "attended", "locked", "methods", "editable"}
    assert (organizer["is_organizer"], organizer["attended"], organizer["locked"]) == (
        True,
        True,
        True,
    )
    assert (organizer["methods"], organizer["editable"]) == (["author"], False)
    assert organizer["person"]["display_name"] == "Zarina"
    assert (first["attended"], first["methods"], first["editable"], first["locked"]) == (
        False,
        [],
        True,
        False,
    )
    assert (second["attended"], second["methods"]) == (True, ["qr"])
    assert body["pagination"]["total_items"] == 3


def test_the_roster_list_query_fields(stage: Stage) -> None:
    aru, bolat, dana = stage.going("Aru"), stage.going("Bolat"), stage.going("Dana")
    organizer = stage.organizer.id

    assert _ids(stage.roster(sorting_method="asc", sort_key="display_name")) == [
        organizer,
        aru.id,
        bolat.id,
        dana.id,
    ]
    assert _ids(stage.roster()) == [organizer, aru.id, bolat.id, dana.id]  # default asc
    assert _ids(stage.roster(sorting_method="desc")) == [organizer, dana.id, bolat.id, aru.id]
    paged = stage.roster(page_number=2, limit=2)
    assert _ids(paged) == [bolat.id, dana.id]
    assert paged.json()["pagination"] == {
        "page": 2,
        "limit": 2,
        "total_items": 4,
        "total_pages": 2,
        "has_next": False,
        "has_previous": True,
    }
    assert _ids(stage.roster(page_number=3, limit=2)) == []
    assert len(_ids(stage.roster(limit=100))) == 4
    _assert_code(stage.roster(sort_key="joined_at"), 422, "INVALID_SORT_KEY")
    for bad in (
        {"sort_key": ""},
        {"sorting_method": "sideways"},
        {"page_number": 0},
        {"limit": 0},
        {"limit": 101},
        {"limit": "many"},
    ):
        _assert_code(stage.roster(**bad), 422, "VALIDATION_FAILED")


def test_the_roster_refusals(stage: Stage, doubles: Doubles) -> None:
    stranger = stage.user("Stranger")
    _assert_code(stage.roster(user=stranger), 403, "NOT_EVENT_ORGANIZER")

    later = Stage(stage.client, stage.settings, doubles, start_at=NOW + timedelta(hours=1))
    _assert_code(later.roster(), 409, "CHECK_OFF_NOT_OPEN")

    response = stage.client.get(
        f"/v1/events/{uuid4()}/attendance/roster", headers=headers_for(stage.organizer)
    )
    _assert_code(response, 404, "EVENT_NOT_FOUND")


def test_after_end_plus_24_h_the_roster_is_read_only_and_check_off_is_closed(
    stage: Stage, doubles: Doubles
) -> None:
    closed = Stage(stage.client, stage.settings, doubles, start_at=NOW - timedelta(hours=27))
    aru = closed.going("Aru")

    response = closed.roster()

    assert [item["editable"] for item in response.json()["items"]] == [False, False]
    _assert_code(closed.check_off(mark=[aru.id]), 409, "CHECK_OFF_WINDOW_CLOSED")


# --- check-off ----------------------------------------------------------------------------


def test_ticking_writes_records_logs_and_events_together_and_returns_the_summary(
    stage: Stage,
) -> None:
    _record(stage.event_id, stage.organizer.id, ["author"], is_author=True)
    aru, bolat = stage.going("Aru"), stage.going("Bolat")
    stage.going("Dana")
    _record(stage.event_id, bolat.id, ["qr"])

    response = stage.check_off(mark=[aru.id, bolat.id])

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AttendanceSummaryResponse")
    assert (body["marked_count"], body["total_count"], body["phase"]) == (3, 4, "marking")
    written = _written(stage.event_id)
    created, merged = written.active(aru.id), written.active(bolat.id)
    assert (created.methods, created.created_by) == (["checkoff"], stage.organizer.id)
    assert merged.methods == ["qr", "checkoff"]
    assert {(log.user_id, log.action, log.method, log.actor_kind) for log in written.logs} == {
        (aru.id, "add", "checkoff", "organizer"),
        (bolat.id, "add", "checkoff", "organizer"),
    }
    assert all(log.actor_id == stage.organizer.id and log.reason is None for log in written.logs)
    [event] = written.events  # the merge emits no second `record.created` (D-ATT-17)
    assert (event.name, event.payload["user_id"], event.payload["methods"]) == (
        RECORD_CREATED,
        str(aru.id),
        ["check_off"],
    )
    rows = stage.roster().json()["items"]
    assert [(row["attended"], row["methods"]) for row in rows[1:]] == [
        (True, ["checkoff"]),
        (True, ["qr", "checkoff"]),
        (False, []),
    ]


def test_unticking_a_qr_record_needs_the_confirmation_then_removes_the_record(
    stage: Stage,
) -> None:
    aru, bolat = stage.going("Aru"), stage.going("Bolat")
    _record(stage.event_id, aru.id, ["qr", "checkoff"])
    _record(stage.event_id, bolat.id, ["checkoff"])

    refused = stage.check_off(unmark=[aru.id, bolat.id])

    _assert_code(refused, 409, "ATTENDANCE_QR_REMOVAL_CONFIRMATION_REQUIRED")
    unchanged = _written(stage.event_id)
    assert (unchanged.logs, unchanged.events) == ([], [])
    assert unchanged.active(bolat.id) is not None

    response = stage.check_off(unmark=[aru.id, bolat.id], confirm_qr_removal=True)

    assert response.status_code == 200, response.text
    assert response.json()["marked_count"] == 0
    written = _written(stage.event_id)
    assert (written.active(aru.id), written.active(bolat.id)) == (None, None)
    assert sorted((str(log.user_id), log.action, log.method) for log in written.logs) == sorted(
        [
            (str(aru.id), "remove", "qr"),
            (str(aru.id), "remove", "checkoff"),
            (str(bolat.id), "remove", "checkoff"),
        ]
    )
    assert [event.name for event in written.events] == [RECORD_REMOVED, RECORD_REMOVED]
    payload = written.events[0].payload
    assert (payload["actor_kind"], payload["is_author"]) == ("organizer", False)
    roster = stage.roster().json()["items"]
    assert [(item["attended"], item["methods"]) for item in roster[1:]] == [
        (False, []),
        (False, []),
    ]


def test_check_off_refusals_change_nothing(stage: Stage) -> None:
    aru = stage.going("Aru")
    stranger = stage.user("Waitlisted Dana")

    _assert_code(
        stage.check_off(mark=[aru.id, stranger.id]), 422, "ATTENDANCE_USER_NOT_PARTICIPANT"
    )
    _assert_code(
        stage.check_off(unmark=[stage.organizer.id]), 409, "ATTENDANCE_AUTHOR_RECORD_LOCKED"
    )
    _assert_code(stage.check_off(mark=[aru.id], unmark=[aru.id]), 422, "VALIDATION_FAILED")
    _assert_code(stage.check_off(mark=[aru.id], location="43.2,76.9"), 422, "VALIDATION_FAILED")
    response = stage.client.post(
        f"/v1/events/{stage.event_id}/attendance/check-off",
        headers=headers_for(aru),
        json={"mark_user_ids": [str(aru.id)], "unmark_user_ids": []},
    )
    _assert_code(response, 403, "NOT_EVENT_ORGANIZER")
    written = _written(stage.event_id)
    assert (written.records, written.logs, written.events) == ([], [], [])


def test_check_off_before_the_start_is_not_open(stage: Stage, doubles: Doubles) -> None:
    later = Stage(stage.client, stage.settings, doubles, start_at=NOW + timedelta(hours=1))
    aru = later.going("Aru")

    _assert_code(later.check_off(mark=[aru.id]), 409, "CHECK_OFF_NOT_OPEN")


def test_a_person_who_left_after_scanning_can_be_unticked(stage: Stage) -> None:
    left = stage.user("Dana")
    _record(stage.event_id, left.id, ["qr"])

    response = stage.check_off(unmark=[left.id], confirm_qr_removal=True)

    assert response.status_code == 200, response.text
    written = _written(stage.event_id)
    assert written.active(left.id) is None
    assert [event.name for event in written.events] == [RECORD_REMOVED]
