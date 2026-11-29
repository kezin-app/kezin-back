"""`GET /v1/app-config` against the stack (BRQ-01 S9, R15, AC16, AC17; BRQ-14 S3.4, R7, AC7, AC8)."""

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.client_limits import CLIENT_LIMITS
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_models import (
    AppMaintenanceWindowModel,
    AppMapConfigModel,
    AppVersionModel,
)
from app.modules.app_configs.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyAppConfigRepository,
)
from tests.error_contract import assert_error_response
from tests.integration_helpers import run_db_operation

pytestmark = pytest.mark.integration

URL = "/v1/app-config"
INSTANCE = "synthetic-instance-0001"
TILE = "https://tile.example.test/{z}/{x}/{y}.png"


def _seed(minimum: str = "1.2.0", latest: str = "1.4.0") -> None:
    async def run(session: AsyncSession) -> None:
        for platform in ("ios", "android", "web"):
            session.add(
                AppVersionModel(
                    platform=platform,
                    latest_version=latest,
                    minimum_version=minimum,
                    store_url=None
                    if platform == "web"
                    else f"https://store.example.test/{platform}",
                )
            )
        session.add(
            AppMapConfigModel(
                id=1,
                tile_url_template=TILE,
                attribution_text="© OpenStreetMap contributors",
                attribution_url="https://www.openstreetmap.org/copyright",
                min_zoom=1,
                max_zoom=18,
                default_center_lat=Decimal("43.236392"),
                default_center_lng=Decimal("76.945728"),
            )
        )
        session.add(AppMaintenanceWindowModel(id=1))
        await session.commit()

    run_db_operation(run)


@pytest.fixture()
def client(integration_client: TestClient) -> Generator[TestClient]:
    _seed()
    yield integration_client


def _get(client: TestClient, **headers: str) -> httpx.Response:
    return client.get(URL, headers={"X-Client-Instance": INSTANCE, **headers})


def test_without_headers_the_response_has_no_version_gate_and_carries_the_cache_headers(
    client: TestClient,
) -> None:
    response = _get(client)

    assert response.status_code == 200
    body = response.json()
    assert body["version_gate"] is None
    assert response.headers["Cache-Control"] == "public, max-age=300"
    vary = {value.strip() for value in response.headers["Vary"].split(",")}
    assert {"Accept-Language", "X-Client-Platform", "X-App-Version"} <= vary
    assert body["map"] == {
        "tile_url_template": TILE,
        "attribution_text": "© OpenStreetMap contributors",
        "attribution_url": "https://www.openstreetmap.org/copyright",
        "min_zoom": 1,
        "max_zoom": 18,
        "default_center": {"lat": 43.236392, "lng": 76.945728},
    }
    assert body["limits"]["minimum_age_years"] == 18
    assert body["limits"]["image_content_types"] == list(CLIENT_LIMITS.image_content_types)
    assert datetime.fromisoformat(body["fetched_at"]).tzinfo is not None


@pytest.mark.parametrize(
    ("platform", "version", "update"),
    [
        ("ios", "1.1.9", "mandatory"),
        ("ios", "1.3.0", "optional"),
        ("ios", "1.4.0", "none"),
        ("android", "0.9.0", "mandatory"),
        ("web", "0.9.0", "optional"),
        ("web", "1.4.0", "none"),
    ],
)
def test_the_update_state_follows_platform_and_version(
    client: TestClient, platform: str, version: str, update: str
) -> None:
    response = _get(client, **{"X-Client-Platform": platform, "X-App-Version": version})

    gate = response.json()["version_gate"]
    assert (gate["platform"], gate["update"]) == (platform, update)
    assert (gate["latest_version"], gate["minimum_version"]) == ("1.4.0", "1.2.0")
    assert gate["store_url"] == (
        None if platform == "web" else f"https://store.example.test/{platform}"
    )


def test_a_platform_without_an_app_version_gets_update_none(client: TestClient) -> None:
    gate = _get(client, **{"X-Client-Platform": "ios"}).json()["version_gate"]

    assert gate["update"] == "none"


def test_raising_the_minimum_changes_the_state_of_the_same_client(client: TestClient) -> None:
    headers = {"X-Client-Platform": "ios", "X-App-Version": "1.3.0"}
    assert _get(client, **headers).json()["version_gate"]["update"] == "optional"

    async def raise_minimum(session: AsyncSession) -> None:
        row = await session.get(AppVersionModel, "ios")
        assert row is not None
        row.minimum_version = "1.3.5"
        await session.commit()

    run_db_operation(raise_minimum)

    assert _get(client, **headers).json()["version_gate"]["update"] == "mandatory"


@pytest.mark.parametrize(
    "headers",
    [{"X-Client-Platform": "desktop"}, {"X-App-Version": "1.0"}],
)
def test_an_invalid_header_is_a_validation_error(
    client: TestClient, headers: dict[str, str]
) -> None:
    response = _get(client, **headers)

    assert response.status_code == 422


def test_the_sixty_first_request_in_a_minute_is_rate_limited(client: TestClient) -> None:
    statuses = [_get(client).status_code for _ in range(60)]
    assert set(statuses) == {200}

    response = _get(client)

    assert_error_response(response, status=429, error_code="RATE_LIMITED")


def test_the_repository_reads_the_seeded_rows(client: TestClient) -> None:
    async def run(session: AsyncSession) -> Any:
        _repository = SqlAlchemyAppConfigRepository(session)
        return await _repository.get_version("ios"), await _repository.get_version("nope")

    ios, missing = run_db_operation(run)

    assert ios is not None and ios.latest_version == "1.4.0"
    assert missing is None


def _set_window(starts_at: datetime | None, ends_at: datetime | None) -> None:
    async def run(session: AsyncSession) -> None:
        row = await session.get(AppMaintenanceWindowModel, 1)
        assert row is not None
        row.starts_at, row.ends_at = starts_at, ends_at
        await session.commit()

    run_db_operation(run)


def test_no_window_shows_null_maintenance(client: TestClient) -> None:
    assert _get(client).json()["maintenance"] is None


def test_a_window_inside_24_hours_is_shown_and_becomes_active(client: TestClient) -> None:
    now = datetime.now(UTC)
    _set_window(now + timedelta(hours=3), now + timedelta(hours=6))
    upcoming = _get(client).json()["maintenance"]

    _set_window(now - timedelta(hours=1), now + timedelta(hours=2))
    running = _get(client).json()["maintenance"]

    assert upcoming["is_active"] is False
    assert running["is_active"] is True
    assert datetime.fromisoformat(running["ends_at"]) > now


def test_a_window_further_away_or_already_over_is_hidden_and_clearing_hides_it(
    client: TestClient,
) -> None:
    now = datetime.now(UTC)
    _set_window(now + timedelta(days=2), now + timedelta(days=2, hours=2))
    assert _get(client).json()["maintenance"] is None
    _set_window(now - timedelta(hours=5), now - timedelta(hours=1))
    assert _get(client).json()["maintenance"] is None
    _set_window(now - timedelta(hours=1), now + timedelta(hours=1))
    assert _get(client).json()["maintenance"] is not None

    _set_window(None, None)

    assert _get(client).json()["maintenance"] is None
