"""The regulator dashboard through the real app, the migrated tables and the real audits service
(analytics story 22-10; analytics.admin.yaml; BRQ-13 S4 steps 1-3, R9, A13, AC10; BRQ-14 R12)."""

from collections.abc import Generator, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext
from app.common.localization.service import translate_in
from app.core.database import SqlAlchemyUnitOfWork, get_db
from app.core.dependencies import get_admin_audit_context
from app.modules.analytics.api.dependencies import (
    export_kz_user_counts_use_case,
    get_kz_user_count_summary_use_case,
)
from app.modules.analytics.api.schemas import GUEST_ESTIMATE_BASIS_KEY
from app.modules.analytics.application.use_cases.export_kz_user_counts import (
    ExportKzUserCountsUseCase,
)
from app.modules.analytics.application.use_cases.get_kz_user_count_summary import (
    GetKzUserCountSummaryUseCase,
)
from app.modules.analytics.domain.entities import KzDailyCount
from app.modules.analytics.infrastructure.persistence.sqlalchemy_kz_count_repository import (
    SqlAlchemyKzCountRepository,
)
from app.modules.analytics.infrastructure.persistence.sqlalchemy_models import (
    KzDailyCountModel,
    KzMonthlyCountModel,
)
from app.modules.audits.infrastructure.persistence.sqlalchemy_models import AuditAccessEntryModel
from tests.auth.staff_harness import Staff
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, run_db_operation

pytestmark = pytest.mark.integration

BASE = "/v1/admin/analytics/kz-user-counts"
# 2026-12-04 19:30 UTC is 2026-12-05 00:30 in Almaty: the last complete month is November.
NOW = datetime(2026, 12, 4, 19, 30, tzinfo=UTC)
COMPUTED_AT = datetime(2026, 12, 4, 19, 15, tzinfo=UTC)
METHOD = "auth-activity-v1"
NOVEMBER = {
    date(2026, 11, 1): (100, 30),
    date(2026, 11, 2): (101, None),
    date(2026, 11, 15): (250, 9),
    date(2026, 11, 30): (77, 0),
}
OUTSIDE = {date(2026, 10, 31): (9000, 900), date(2026, 12, 3): (5, 1)}
MONTHLY = {"2026-05": 99_999, "2026-07": 400, "2026-10": 500, "2026-11": 601}


@pytest.fixture
def client(integration_client: TestClient) -> Generator[TestClient]:
    yield integration_client
    integration_client.app.dependency_overrides.clear()  # type: ignore[attr-defined]


def _headers(client: TestClient, role: str = "admin") -> dict[str, str]:
    response = Staff(role).sign_in(client)
    assert response.status_code == 200, response.text
    return auth_headers(response.json()["access_token"])


def _seed(daily: dict[date, tuple[int, int | None]], monthly: dict[str, int]) -> None:
    async def operation(session: Any) -> None:
        for day, (count, guests) in daily.items():
            session.add(
                KzDailyCountModel(
                    day=day,
                    count=count,
                    guest_estimate=guests,
                    method_version=METHOD,
                    computed_at=COMPUTED_AT,
                )
            )
        for month, users in monthly.items():
            session.add(
                KzMonthlyCountModel(
                    month=month,
                    unique_users=users,
                    average_daily=Decimal("1.00"),
                    method_version=METHOD,
                    computed_at=COMPUTED_AT,
                )
            )
        await session.commit()

    run_db_operation(operation)


def _export_entries() -> list[AuditAccessEntryModel]:
    async def read(session: Any) -> list[AuditAccessEntryModel]:
        statement = select(AuditAccessEntryModel).where(
            AuditAccessEntryModel.access_kind == "csv_export"
        )
        return list((await session.execute(statement)).scalars())

    return run_db_operation(read)


def _fixed_clock_summary(session: AsyncSession = Depends(get_db)) -> GetKzUserCountSummaryUseCase:
    return GetKzUserCountSummaryUseCase(SqlAlchemyKzCountRepository(session), clock=lambda: NOW)


def test_the_summary_averages_the_seeded_rows(client: TestClient) -> None:
    _seed({**NOVEMBER, **OUTSIDE}, MONTHLY)
    client.app.dependency_overrides[get_kz_user_count_summary_use_case] = _fixed_clock_summary  # type: ignore[attr-defined]

    response = client.get(f"{BASE}/summary", headers={**_headers(client), "Accept-Language": "en"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminAnalyticsKzUserCountSummaryResponse")
    november_counts = [count for count, _ in NOVEMBER.values()]
    assert body["last_month"] == "2026-11"
    # AC10: the monthly average equals the mean of the month's daily counts.
    assert body["average_daily_last_month"] == round(sum(november_counts) / len(november_counts), 2)
    assert body["average_daily_last_month"] == 132.0
    assert body["average_monthly_last_6_months"] == 500.33
    assert body["months_included"] == 3
    assert body["latest_day"] == "2026-12-03"
    assert body["latest_count"] == 5
    all_counts = [count for count, _ in {**NOVEMBER, **OUTSIDE}.values()]
    assert body["rolling_30_day_average"] == round(sum(all_counts) / len(all_counts), 2)
    assert body["alert_threshold"] == 80000
    assert body["threshold_exceeded"] is False
    assert body["method_version"] == METHOD
    assert body["guest_estimate"]["average_daily_last_month"] == 13.0
    assert body["guest_estimate"]["is_estimate"] is True
    assert "estimate" in body["guest_estimate"]["basis"].lower()


@pytest.mark.parametrize("language", ["ru", "kk", "en"])
def test_the_guest_basis_follows_the_request_language(client: TestClient, language: str) -> None:
    _seed(NOVEMBER, {})
    client.app.dependency_overrides[get_kz_user_count_summary_use_case] = _fixed_clock_summary  # type: ignore[attr-defined]

    response = client.get(
        f"{BASE}/summary", headers={**_headers(client), "Accept-Language": language}
    )

    assert response.status_code == 200, response.text
    expected = translate_in(language, GUEST_ESTIMATE_BASIS_KEY).format(views_per_session=3)
    assert expected != GUEST_ESTIMATE_BASIS_KEY
    assert response.json()["guest_estimate"]["basis"] == expected


def test_the_summary_without_data_is_empty(client: TestClient) -> None:
    response = client.get(f"{BASE}/summary", headers=_headers(client, "super_admin"))

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "AdminAnalyticsKzUserCountSummaryResponse")
    assert body["average_daily_last_month"] is None
    assert body["months_included"] == 0
    assert body["latest_day"] is None
    assert body["guest_estimate"] is None
    assert body["threshold_exceeded"] is False


def test_the_list_pages_and_sorts_the_range(client: TestClient) -> None:
    _seed({**NOVEMBER, **OUTSIDE}, {})
    headers = _headers(client)
    november = {"from": "2026-11-01", "to": "2026-11-30"}

    default = client.get(BASE, headers=headers, params=november)
    ascending = client.get(
        BASE,
        headers=headers,
        params={**november, "sorting_method": "asc", "limit": 2, "page_number": 2},
    )

    assert default.status_code == 200, default.text
    assert_matches_contract_schema(default.json(), "AdminAnalyticsKzDailyCountPageResponse")
    assert [item["day"] for item in default.json()["items"]] == [
        "2026-11-30",
        "2026-11-15",
        "2026-11-02",
        "2026-11-01",
    ]
    assert default.json()["pagination"]["total_items"] == 4
    first = default.json()["items"][-1]
    assert first == {
        "day": "2026-11-01",
        "count": 100,
        "method_version": METHOD,
        "computed_at": "2026-12-04T19:15:00Z",
    }
    assert ascending.status_code == 200, ascending.text
    assert [item["day"] for item in ascending.json()["items"]] == ["2026-11-15", "2026-11-30"]


@pytest.mark.parametrize(
    ("params", "error_code"),
    [
        ({"from": "2026-11-02", "to": "2026-11-01"}, "ANALYTICS_RANGE_INVALID"),
        ({"from": "2025-01-01", "to": "2026-02-06"}, "ANALYTICS_RANGE_INVALID"),
        ({"from": "2026-11-01", "to": "2026-11-30", "sort_key": "count"}, "INVALID_SORT_KEY"),
        ({"from": "2026-11-01", "to": "2026-11-30", "sorting_method": "up"}, "VALIDATION_FAILED"),
        ({"from": "2026-11-01", "to": "2026-11-30", "limit": 0}, "VALIDATION_FAILED"),
        ({"from": "2026-11-01", "to": "2026-11-30", "page_number": 0}, "VALIDATION_FAILED"),
        ({"from": "2026-11-01"}, "VALIDATION_FAILED"),
        ({"from": "", "to": "2026-11-30"}, "VALIDATION_FAILED"),
    ],
)
def test_invalid_list_input_is_refused(
    client: TestClient, params: dict[str, Any], error_code: str
) -> None:
    response = client.get(BASE, headers=_headers(client), params=params)

    assert_error_response(response, status=422, error_code=error_code)


def test_a_400_day_range_is_accepted(client: TestClient) -> None:
    response = client.get(
        BASE, headers=_headers(client), params={"from": "2025-01-01", "to": "2026-02-05"}
    )

    assert response.status_code == 200, response.text


def test_the_export_is_date_count_csv_with_an_access_entry(client: TestClient) -> None:
    _seed({**NOVEMBER, **OUTSIDE}, {})
    staff = Staff("admin")
    signed_in = staff.sign_in(client)
    assert signed_in.status_code == 200, signed_in.text

    response = client.get(
        f"{BASE}/export",
        headers=auth_headers(signed_in.json()["access_token"]),
        params={"from": "2026-11-01", "to": "2026-11-30"},
    )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"].startswith("attachment;")
    assert response.text == (
        "date,count\n2026-11-01,100\n2026-11-02,101\n2026-11-15,250\n2026-11-30,77\n"
    )
    (entry,) = _export_entries()
    assert entry.actor_id == staff.user_id
    assert entry.object_type == "analytics_kz_user_counts"
    assert entry.object_id is None
    assert entry.details == {"from": "2026-11-01", "to": "2026-11-30"}


def test_an_invalid_export_range_writes_no_entry(client: TestClient) -> None:
    response = client.get(
        f"{BASE}/export",
        headers=_headers(client),
        params={"from": "2026-11-30", "to": "2026-11-01"},
    )

    assert_error_response(response, status=422, error_code="ANALYTICS_RANGE_INVALID")
    assert _export_entries() == []


class _FailingReadRepository(SqlAlchemyKzCountRepository):
    async def list_daily(self, first: date, last: date) -> Sequence[KzDailyCount]:
        raise RuntimeError("export read failed")


def _failing_export(
    session: AsyncSession = Depends(get_db),
    audit: AdminAuditContext = Depends(get_admin_audit_context),
) -> ExportKzUserCountsUseCase:
    return ExportKzUserCountsUseCase(
        _FailingReadRepository(session), audit, session, SqlAlchemyUnitOfWork(session)
    )


def test_a_failed_export_rolls_its_access_entry_back(integration_settings: Any) -> None:
    from app.main import create_app

    application = create_app()
    application.dependency_overrides[export_kz_user_counts_use_case] = _failing_export
    with TestClient(application, raise_server_exceptions=False) as failing_client:
        response = failing_client.get(
            f"{BASE}/export",
            headers=_headers(failing_client),
            params={"from": "2026-11-01", "to": "2026-11-30"},
        )

    assert_error_response(response, status=500, error_code="INTERNAL_ERROR")
    assert _export_entries() == []


@pytest.mark.parametrize("role", ["moderator", "support"])
@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/summary", {}),
        ("", {"from": "2026-11-01", "to": "2026-11-30"}),
        ("/export", {"from": "2026-11-01", "to": "2026-11-30"}),
    ],
)
def test_moderator_and_support_are_forbidden(
    client: TestClient, role: str, path: str, params: dict[str, str]
) -> None:
    response = client.get(f"{BASE}{path}", headers=_headers(client, role), params=params)

    assert_error_response(response, status=403, error_code="FORBIDDEN")
    assert _export_entries() == []


@pytest.mark.parametrize("role", ["super_admin", "admin"])
def test_super_admin_and_admin_may_export(client: TestClient, role: str) -> None:
    response = client.get(
        f"{BASE}/export",
        headers=_headers(client, role),
        params={"from": "2026-11-01", "to": "2026-11-30"},
    )

    assert response.status_code == 200, response.text
    assert response.text == "date,count\n"


def test_a_request_without_a_staff_token_is_refused(client: TestClient) -> None:
    response = client.get(f"{BASE}/summary")

    assert_error_response(response, status=401, error_code="INVALID_TOKEN")
