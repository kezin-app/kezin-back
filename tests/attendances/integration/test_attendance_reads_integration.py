"""CAP-4 through the real app and PostgreSQL: `attendances_get_qr_code`,
`attendances_get_my_attendance` and `attendances_get_summary`, and the record repository reads
they use (BRQ-06 S1 steps 1 and 3, S2 step 2, R1, R2, R8, R11, A9, AC14, AC15). Events and
participations are not built: doubles stand for `EventReader` and `EventMembershipReader`."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.event_facts import EventFacts
from app.core.dependencies import get_event_membership_reader, get_event_reader
from app.modules.attendances.domain.enums import AttendanceMethod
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


def _record(
    event_id: UUID,
    user_id: UUID,
    methods: list[str],
    *,
    is_author: bool = False,
    removed: bool = False,
    created_at: datetime = NOW,
) -> None:
    async def write(session: AsyncSession) -> None:
        session.add(
            AttendanceRecordModel(
                event_id=event_id,
                user_id=user_id,
                is_author=is_author,
                methods=methods,
                created_at=created_at,
                created_by=user_id,
                removed_at=NOW if removed else None,
                updated_at=created_at,
            )
        )
        await session.commit()

    run_db_operation(write)


def _get(client: TestClient, user: AuthenticatedUser, event_id: UUID, what: str) -> Any:
    return client.get(f"/v1/events/{event_id}/attendance/{what}", headers=headers_for(user))


def _assert_code(response: Any, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert response.json()["details"]["error_code"] == code


def test_the_record_repository_reads_active_records_with_and_without_the_author() -> None:
    event_id, organizer, guest, gone = uuid4(), uuid4(), uuid4(), uuid4()
    _record(event_id, organizer, ["author"], is_author=True)
    _record(event_id, guest, ["qr", "checkoff"])
    _record(event_id, gone, ["checkoff"], removed=True)
    _record(uuid4(), guest, ["qr"])

    async def read(session: AsyncSession) -> tuple[Any, Any, int, int]:
        records = SqlAlchemyAttendanceRecordRepository(session)
        return (
            await records.get_active(event_id, guest),
            await records.get_active(event_id, gone),
            await records.count_active(event_id, include_author=True),
            await records.count_active(event_id, include_author=False),
        )

    mine, removed, with_author, without_author = run_db_operation(read)

    assert mine is not None
    assert mine.methods == {AttendanceMethod.QR, AttendanceMethod.CHECKOFF}
    assert (mine.event_id, mine.user_id, mine.is_author) == (event_id, guest, False)
    assert removed is None
    assert (with_author, without_author) == (2, 1)


def test_the_organizer_reads_the_qr_code_and_the_summary(
    integration_client: TestClient, integration_settings: Any, doubles: Doubles
) -> None:
    organizer = new_user(integration_client, integration_settings)
    start = NOW + timedelta(minutes=20)
    event = _published(doubles, organizer.id, start)
    going = [uuid4(), uuid4(), uuid4()]
    doubles.memberships.join(event.event_id, *going)
    _record(event.event_id, going[0], ["qr"])
    _record(event.event_id, going[1], ["checkoff"], removed=True)

    code = _get(integration_client, organizer, event.event_id, "qr-code")
    summary = _get(integration_client, organizer, event.event_id, "summary")

    assert code.status_code == 200, code.text
    body = code.json()
    assert_matches_contract_schema(body, "AttendanceQrCodeResponse")
    signer = HmacQrTokenSigner(integration_settings.attendance_qr_secret)
    assert body["token"] == signer.sign(event.event_id, 1)
    assert body["state"] == "active"
    assert (body["participant_records_count"], body["participants_count"]) == (1, 3)
    assert datetime.fromisoformat(body["valid_from"]) == start - timedelta(hours=1)
    assert datetime.fromisoformat(body["valid_to"]) == event.end_at + timedelta(hours=2)

    assert summary.status_code == 200, summary.text
    totals = summary.json()
    assert_matches_contract_schema(totals, "AttendanceSummaryResponse")
    assert (totals["marked_count"], totals["total_count"]) == (1, 4)
    assert totals["phase"] == "before_start"
    assert totals["recording_status"] == "pending"
    assert not any("percent" in key for key in totals)


def test_the_summary_counts_the_author_record_while_marking(
    integration_client: TestClient, integration_settings: Any, doubles: Doubles
) -> None:
    organizer = new_user(integration_client, integration_settings)
    event = _published(doubles, organizer.id, NOW - timedelta(minutes=30))
    doubles.memberships.join(event.event_id, uuid4())
    _record(event.event_id, organizer.id, ["author"], is_author=True)

    totals = _get(integration_client, organizer, event.event_id, "summary").json()

    assert (totals["marked_count"], totals["total_count"]) == (1, 2)
    assert totals["phase"] == "marking"


def test_organizer_operations_refuse_with_the_contract_codes(
    integration_client: TestClient, integration_settings: Any, doubles: Doubles
) -> None:
    organizer = new_user(integration_client, integration_settings)
    other = new_user(integration_client, integration_settings)
    event = _published(doubles, organizer.id, NOW + timedelta(days=1))

    for what in ("qr-code", "summary"):
        _assert_code(
            _get(integration_client, other, event.event_id, what), 403, "NOT_EVENT_ORGANIZER"
        )
        _assert_code(_get(integration_client, organizer, uuid4(), what), 404, "EVENT_NOT_FOUND")

    doubles.events.add(replace(event, state="cancelled", cancelled_at=NOW))
    for what in ("qr-code", "summary"):
        _assert_code(
            _get(integration_client, organizer, event.event_id, what),
            409,
            "ATTENDANCE_NOT_AVAILABLE",
        )

    unknown_state = doubles.events.add(make_event_facts(organizer_id=organizer.id))
    _assert_code(
        _get(integration_client, organizer, unknown_state.event_id, "qr-code"),
        409,
        "ATTENDANCE_NOT_AVAILABLE",
    )


def test_a_participant_reads_only_their_own_record(
    integration_client: TestClient, integration_settings: Any, doubles: Doubles
) -> None:
    organizer = new_user(integration_client, integration_settings)
    me = new_user(integration_client, integration_settings)
    event = _published(doubles, organizer.id, NOW - timedelta(minutes=10))
    doubles.memberships.join(event.event_id, me.id)
    recorded_at = NOW - timedelta(minutes=5)
    _record(event.event_id, me.id, ["checkoff", "qr"], created_at=recorded_at)
    _record(event.event_id, uuid4(), ["qr"])

    response = _get(integration_client, me, event.event_id, "me")

    assert response.status_code == 200, response.text
    body = response.json()
    # The contract body checker does not take `uniqueItems`; the keys are checked here and the
    # schema on the empty answer below.
    assert set(body) == {"event_id", "record", "qr_window"}
    assert set(body["record"]) == {"methods", "recorded_at"}
    assert body["event_id"] == str(event.event_id)
    assert body["record"]["methods"] == ["qr", "checkoff"]
    assert datetime.fromisoformat(body["record"]["recorded_at"]) == recorded_at
    assert datetime.fromisoformat(body["qr_window"]["valid_from"]) == event.start_at - timedelta(
        hours=1
    )

    async def remove(session: AsyncSession) -> None:
        await session.execute(
            delete(AttendanceRecordModel).where(AttendanceRecordModel.event_id == event.event_id)
        )
        await session.commit()

    run_db_operation(remove)
    empty = _get(integration_client, me, event.event_id, "me").json()
    assert_matches_contract_schema(empty, "AttendanceMeResponse")
    assert empty["record"] is None
    _assert_code(_get(integration_client, me, uuid4(), "me"), 404, "EVENT_NOT_FOUND")


def test_the_qr_secret_never_reaches_a_response(
    integration_client: TestClient, integration_settings: Any, doubles: Doubles
) -> None:
    organizer = new_user(integration_client, integration_settings)
    event = _published(doubles, organizer.id, NOW + timedelta(hours=3))

    response = _get(integration_client, organizer, event.event_id, "qr-code")

    assert integration_settings.attendance_qr_secret not in response.text
