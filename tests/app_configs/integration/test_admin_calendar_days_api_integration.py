"""`admin_app_configs_list_calendar_days` and `admin_app_configs_update_calendar_day` through the
real app and the migrated tables (story 5-9; BRQ-13 R2, AC2, AC11, R6; BRQ-02 R7; D-29)."""

from collections.abc import Generator
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.pagination.schemas import SortingMethod
from app.core.database import SqlAlchemyUnitOfWork, create_engine, create_session_maker
from app.core.dependencies import get_audit_service
from app.core.outbox.store import OutboxStore
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_admin_app_calendar_day_repository import (
    SqlAlchemyAdminAppCalendarDayRepository,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_models import (
    AppWorkingCalendarModel,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyWorkingCalendarRepository,
)
from app.modules.app_configs.public.working_day_calendar_reader import (
    AppConfigsWorkingDayCalendarReader,
)
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditActionEntryModel
from app.modules.users.application.dto import RequestAccountDeletionCommand
from app.modules.users.application.use_cases.request_account_deletion import (
    RequestAccountDeletionUseCase,
)
from app.modules.users.domain.enums import DeletionReason
from app.modules.users.infrastructure.persistence.sqlalchemy_account_deletion_repository import (
    SqlAlchemyAccountDeletionRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_account_hold_repository import (
    SqlAlchemyAccountHoldRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_consent_repository import (
    SqlAlchemyConsentRepository,
)
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserDeletionModel
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import (
    auth_headers,
    create_authenticated_user,
    open_session,
    run_db_operation,
)
from tests.sms_sign_in import discard_sms, restore_sms
from tests.users.integration.test_account_holds_integration import Stack
from tests.users.integration.test_account_holds_integration import _run as run_with_stack

pytestmark = pytest.mark.integration

LIST_URL = "/v1/admin/app-config/working-calendar"
ACTION = "app_configs.calendar_day.updated"
EARLIER = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)
ALMATY = ZoneInfo("Asia/Almaty")
SEEDED = {
    date(2026, 2, 27): (False, "February holiday"),
    date(2026, 3, 9): (False, "Women's day transfer"),
    date(2026, 3, 14): (True, "Working Saturday"),
    date(2026, 4, 1): (False, "April holiday"),
}


def _seed() -> None:
    async def run(session: AsyncSession) -> None:
        session.add_all(
            [
                AppWorkingCalendarModel(
                    day=day, is_working_day=working, note=note, updated_at=EARLIER
                )
                for day, (working, note) in SEEDED.items()
            ]
        )
        await session.commit()

    run_db_operation(run)


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    discard_sms(integration_client.app)
    _seed()
    yield integration_client
    restore_sms(integration_client.app)


def _staff(client: TestClient, role: str) -> tuple[Staff, dict[str, str]]:
    staff = Staff(role)
    response = staff.sign_in(client)
    assert response.status_code == 200
    return staff, auth_headers(response.json()["access_token"])


def _row(day: date) -> AppWorkingCalendarModel | None:
    async def read(session: AsyncSession) -> AppWorkingCalendarModel | None:
        return await session.get(AppWorkingCalendarModel, day)

    return run_db_operation(read)


def _stored_rows() -> dict[date, tuple[bool, str | None, UUID | None, datetime]]:
    async def read(
        session: AsyncSession,
    ) -> dict[date, tuple[bool, str | None, UUID | None, datetime]]:
        rows = await session.scalars(select(AppWorkingCalendarModel))
        return {
            row.day: (row.is_working_day, row.note, row.updated_by, row.updated_at) for row in rows
        }

    return run_db_operation(read)


def _audits() -> list[AuditActionEntryModel]:
    async def read(session: AsyncSession) -> list[AuditActionEntryModel]:
        rows = await session.execute(
            select(AuditActionEntryModel)
            .where(AuditActionEntryModel.action == ACTION)
            .order_by(AuditActionEntryModel.seq)
        )
        return list(rows.scalars())

    return run_db_operation(read)


def _days(response: Any) -> list[str]:
    return [item["day"] for item in response.json()["items"]]


def test_support_lists_every_row_sorted_by_day(client: TestClient) -> None:
    _, headers = _staff(client, "support")

    response = client.get(LIST_URL, headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminAppCalendarDayPageResponse")
    assert _days(response) == ["2026-02-27", "2026-03-09", "2026-03-14", "2026-04-01"]
    assert body["pagination"]["total_items"] == 4
    assert body["items"][2] == {
        "day": "2026-03-14",
        "is_working_day": True,
        "note": "Working Saturday",
        "updated_at": body["items"][2]["updated_at"],
    }
    assert datetime.fromisoformat(body["items"][2]["updated_at"]) == EARLIER


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"from": "2026-03-01", "to": "2026-03-31"}, ["2026-03-09", "2026-03-14"]),
        ({"from": "2026-03-09", "to": "2026-03-14"}, ["2026-03-09", "2026-03-14"]),
        ({"from": "2026-03-10"}, ["2026-03-14", "2026-04-01"]),
        ({"to": "2026-03-09"}, ["2026-02-27", "2026-03-09"]),
        ({"from": "2026-04-01", "to": "2026-03-01"}, []),
    ],
)
def test_the_list_keeps_the_days_within_the_inclusive_bounds(
    client: TestClient, params: dict[str, str], expected: list[str]
) -> None:
    _, headers = _staff(client, "moderator")

    response = client.get(LIST_URL, headers=headers, params=params)

    assert response.status_code == 200, response.text
    assert _days(response) == expected
    assert response.json()["pagination"]["total_items"] == len(expected)


def test_the_list_sorts_by_day_only(client: TestClient) -> None:
    _, headers = _staff(client, "support")

    descending = client.get(LIST_URL, headers=headers, params={"sorting_method": "desc"})
    bad_key = client.get(LIST_URL, headers=headers, params={"sort_key": "note"})

    assert descending.status_code == 200, descending.text
    assert _days(descending) == ["2026-04-01", "2026-03-14", "2026-03-09", "2026-02-27"]
    assert_error_response(bad_key, status=422, error_code="INVALID_SORT_KEY")


@pytest.mark.parametrize("params", [{"from": "2026-13-01"}, {"to": "yesterday"}])
def test_a_bad_bound_is_a_validation_failure(client: TestClient, params: dict[str, str]) -> None:
    _, headers = _staff(client, "support")

    response = client.get(LIST_URL, headers=headers, params=params)

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")


def test_an_admin_inserts_a_transfer_day_with_an_audit_entry(client: TestClient) -> None:
    staff, headers = _staff(client, "admin")

    response = client.put(
        f"{LIST_URL}/2026-05-04",
        headers=headers,
        json={"is_working_day": False, "note": "Transfer"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminAppCalendarDay")
    assert (body["day"], body["is_working_day"], body["note"]) == ("2026-05-04", False, "Transfer")
    row = _row(date(2026, 5, 4))
    assert row is not None
    assert (row.is_working_day, row.note, row.updated_by) == (False, "Transfer", staff.user_id)
    assert datetime.fromisoformat(body["updated_at"]) == row.updated_at
    [entry] = _audits()
    assert entry.actor_id == staff.user_id
    assert entry.module == "app_configs"
    assert entry.object_type == "calendar_day"
    assert entry.object_id is None
    assert entry.reason is None
    assert entry.details == {
        "day": "2026-05-04",
        "before": None,
        "after": {"is_working_day": False, "note": "Transfer"},
    }


def test_a_super_admin_replaces_an_existing_day(client: TestClient) -> None:
    staff, headers = _staff(client, "super_admin")

    response = client.put(
        f"{LIST_URL}/2026-03-09", headers=headers, json={"is_working_day": True, "note": None}
    )

    assert response.status_code == 200, response.text
    assert (response.json()["is_working_day"], response.json()["note"]) == (True, None)
    row = _row(date(2026, 3, 9))
    assert row is not None
    assert (row.is_working_day, row.note, row.updated_by) == (True, None, staff.user_id)
    assert row.updated_at > EARLIER
    [entry] = _audits()
    assert entry.details == {
        "day": "2026-03-09",
        "before": {"is_working_day": False, "note": "Women's day transfer"},
        "after": {"is_working_day": True, "note": None},
    }


@pytest.mark.parametrize(
    ("day", "body"),
    [
        ("2026-02-30", {"is_working_day": False, "note": None}),
        ("not-a-day", {"is_working_day": False, "note": None}),
        ("2026-05-04", {"is_working_day": False, "note": "x" * 201}),
        ("2026-05-04", {"is_working_day": False}),
        ("2026-05-04", {"note": None}),
        ("2026-05-04", {"is_working_day": "false", "note": None}),
        ("2026-05-04", {"is_working_day": 0, "note": None}),
        ("2026-05-04", {"is_working_day": False, "note": None, "reason": "extra"}),
    ],
)
def test_a_request_outside_the_schema_is_a_validation_failure(
    client: TestClient, day: str, body: dict[str, Any]
) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(f"{LIST_URL}/{day}", headers=headers, json=body)

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert _stored_rows() == {
        day: (working, note, None, EARLIER) for day, (working, note) in SEEDED.items()
    }
    assert _audits() == []


def test_a_note_of_two_hundred_characters_is_accepted(client: TestClient) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(
        f"{LIST_URL}/2026-05-04", headers=headers, json={"is_working_day": False, "note": "x" * 200}
    )

    assert response.status_code == 200, response.text


@pytest.mark.parametrize("role", ["moderator", "support"])
def test_a_moderator_or_support_cannot_update(client: TestClient, role: str) -> None:
    _, headers = _staff(client, role)

    response = client.put(
        f"{LIST_URL}/2026-03-09", headers=headers, json={"is_working_day": True, "note": None}
    )

    assert_error_response(response, status=403, error_code="FORBIDDEN")
    row = _row(date(2026, 3, 9))
    assert row is not None and (row.is_working_day, row.updated_by) == (False, None)
    assert _audits() == []


class _FailingAuditService:
    async def record_action(self, session: AsyncSession, entry: Any) -> UUID:
        raise RuntimeError("synthetic audit insert failure")

    async def record_access(self, session: AsyncSession, entry: Any) -> UUID:
        raise RuntimeError("synthetic audit insert failure")


def test_a_failing_audit_insert_creates_or_changes_no_row(client: TestClient) -> None:
    _, headers = _staff(client, "admin")
    overrides = client.app.dependency_overrides  # type: ignore[attr-defined]
    overrides[get_audit_service] = _FailingAuditService
    try:
        inserted = client.put(
            f"{LIST_URL}/2026-05-04", headers=headers, json={"is_working_day": False, "note": None}
        )
        replaced = client.put(
            f"{LIST_URL}/2026-03-09", headers=headers, json={"is_working_day": True, "note": None}
        )
    finally:
        overrides.pop(get_audit_service, None)

    assert (inserted.status_code, replaced.status_code) == (500, 500)
    assert _row(date(2026, 5, 4)) is None
    row = _row(date(2026, 3, 9))
    assert row is not None
    assert (row.is_working_day, row.note, row.updated_by, row.updated_at) == (
        False,
        "Women's day transfer",
        None,
        EARLIER,
    )


def _rolled_back(scenario: Any) -> None:
    async def run(session: AsyncSession) -> None:
        try:
            await scenario(session)
        finally:
            await session.rollback()

    run_db_operation(run)


def test_the_repository_locks_upserts_and_pages_the_rows(client: TestClient) -> None:
    staff_id = UUID("00000000-0000-4000-8000-000000000001")
    now = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)

    async def scenario(session: AsyncSession) -> None:
        repository = SqlAlchemyAdminAppCalendarDayRepository(session)

        locked = await repository.lock(date(2026, 3, 9))
        missing = await repository.lock(date(2026, 5, 4))
        inserted = await repository.upsert(
            date(2026, 5, 4), is_working_day=False, note="Transfer", staff_id=staff_id, now=now
        )
        replaced = await repository.upsert(
            date(2026, 3, 9), is_working_day=True, note=None, staff_id=staff_id, now=now
        )
        page, total = await repository.list_page(
            first=date(2026, 3, 1),
            last=None,
            sort_key="day",
            sorting_method=SortingMethod.ASC,
            offset=1,
            limit=2,
        )

        assert locked is not None and (locked.is_working_day, locked.note) == (
            False,
            "Women's day transfer",
        )
        assert missing is None
        assert (inserted.day, inserted.is_working_day, inserted.note, inserted.updated_at) == (
            date(2026, 5, 4),
            False,
            "Transfer",
            now,
        )
        assert (replaced.is_working_day, replaced.note, replaced.updated_at) == (True, None, now)
        stored = await session.get(AppWorkingCalendarModel, date(2026, 3, 9))
        assert stored is not None and stored.updated_by == staff_id
        assert [row.day for row in page] == [date(2026, 3, 14), date(2026, 4, 1)]
        assert total == 4

    _rolled_back(scenario)


def test_a_day_made_non_working_moves_later_deletion_due_dates_only(
    client: TestClient, integration_settings: Any
) -> None:
    earlier_user = create_authenticated_user(client, integration_settings)
    open_session(integration_settings, earlier_user.id)
    later_user = create_authenticated_user(client, integration_settings)
    open_session(integration_settings, later_user.id)
    requested_at = datetime(2031, 3, 3, 10, 0, tzinfo=ALMATY)

    def request_deletion(user_id: UUID) -> date:
        async def request(stack: Stack, redis: Redis) -> date:
            # A fresh engine per call: each call runs on its own event loop.
            engine = create_engine(
                integration_settings.database_url_async,
                connect_timeout=integration_settings.database_connect_timeout,
            )
            try:
                async with create_session_maker(engine)() as session:
                    use_case = RequestAccountDeletionUseCase(
                        SqlAlchemyAccountHoldRepository(session),
                        SqlAlchemyAccountDeletionRepository(session),
                        SqlAlchemyConsentRepository(session),
                        AppConfigsWorkingDayCalendarReader(
                            SqlAlchemyWorkingCalendarRepository(session)
                        ),
                        OutboxStore(session, stack.events),
                        stack.sessions,
                        stack.access_state,
                        session,
                        SqlAlchemyUnitOfWork(session),
                        clock=lambda: requested_at,
                    )
                    result = await use_case.execute(
                        user_id, RequestAccountDeletionCommand(reason=DeletionReason.USER_REQUEST)
                    )
                    return result.deletion_due_on
            finally:
                await engine.dispose()

        return run_with_stack(integration_settings, request)

    # Fifteen weekdays after Monday 2031-03-03 end on 2031-03-24.
    assert request_deletion(earlier_user.id) == date(2031, 3, 24)

    _, headers = _staff(client, "admin")
    response = client.put(
        f"{LIST_URL}/2031-03-10", headers=headers, json={"is_working_day": False, "note": "Holiday"}
    )
    assert response.status_code == 200, response.text

    assert request_deletion(later_user.id) == date(2031, 3, 25)

    async def stored_due_on(session: AsyncSession) -> date | None:
        return await session.scalar(
            select(UserDeletionModel.due_on).where(UserDeletionModel.user_id == earlier_user.id)
        )

    assert run_db_operation(stored_due_on) == date(2031, 3, 24)


def test_the_list_pages_with_the_total_of_all_rows(client: TestClient) -> None:
    _, headers = _staff(client, "support")

    second = client.get(LIST_URL, headers=headers, params={"limit": 1, "page_number": 2})
    past_end = client.get(LIST_URL, headers=headers, params={"limit": 1, "page_number": 9})

    assert second.status_code == 200, second.text
    assert [item["day"] for item in second.json()["items"]] == ["2026-03-09"]
    assert second.json()["pagination"] == {
        "page": 2,
        "limit": 1,
        "total_items": 4,
        "total_pages": 4,
        "has_next": True,
        "has_previous": True,
    }
    assert past_end.status_code == 200, past_end.text
    assert past_end.json()["items"] == []
    assert past_end.json()["pagination"]["total_items"] == 4


def test_a_padded_note_is_stripped_and_a_blank_note_is_stored_as_null(client: TestClient) -> None:
    _, headers = _staff(client, "admin")

    padded = client.put(
        f"{LIST_URL}/2026-05-04", headers=headers, json={"is_working_day": False, "note": " May "}
    )
    blank = client.put(
        f"{LIST_URL}/2026-05-05", headers=headers, json={"is_working_day": False, "note": "  "}
    )

    assert padded.status_code == 200, padded.text
    assert blank.status_code == 200, blank.text
    assert (padded.json()["note"], blank.json()["note"]) == ("May", None)
    padded_row, blank_row = _row(date(2026, 5, 4)), _row(date(2026, 5, 5))
    assert padded_row is not None and padded_row.note == "May"
    assert blank_row is not None and blank_row.note is None
    assert [entry.details["after"]["note"] for entry in _audits()] == ["May", None]


def test_a_nul_in_the_note_is_a_validation_failure(client: TestClient) -> None:
    _, headers = _staff(client, "admin")

    response = client.put(
        f"{LIST_URL}/2026-05-04",
        headers=headers,
        json={"is_working_day": False, "note": "May\x00"},
    )

    assert_error_response(response, status=422, error_code="VALIDATION_FAILED")
    assert _row(date(2026, 5, 4)) is None
    assert _audits() == []


@pytest.mark.parametrize("role", ["super_admin", "admin", "moderator", "support"])
def test_every_staff_role_reads_the_list(client: TestClient, role: str) -> None:
    _, headers = _staff(client, role)

    response = client.get(LIST_URL, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["pagination"]["total_items"] == 4
