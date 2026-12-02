"""`TextScreeningService` over the stop_word table and the users display-name screen (reports
story 10-11; BRQ-04 S5, R11, A15, AC11; BRQ-01 R11)."""

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.text_screening import ScreenedText, ScreeningVerdict
from app.core import dependencies
from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.modules.reports.infrastructure.integrations.memory_stop_word_cache import (
    MemoryStopWordCache,
)
from app.modules.reports.infrastructure.persistence.sqlalchemy_stop_word_repository import (
    SqlAlchemyStopWordRepository,
)
from app.modules.reports.public.text_screening_service import ReportsTextScreeningService
from tests.error_contract import assert_error_response
from tests.integration_helpers import auth_headers, create_authenticated_user, run_db_operation
from tests.outbox_harness import OutboxHarness
from tests.reports.integration.reports_support import archive_stop_word, seed_stop_word

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch: pytest.MonkeyPatch) -> MemoryStopWordCache:
    cache = MemoryStopWordCache()
    monkeypatch.setattr(dependencies, "_STOP_WORD_CACHE", cache)
    return cache


def _screen(cache: MemoryStopWordCache, *texts: str) -> Any:
    async def run(session: AsyncSession) -> Any:
        service = ReportsTextScreeningService(session, SqlAlchemyStopWordRepository, cache)
        return await service.screen([ScreenedText("title", t) for t in texts])

    return run_db_operation(run)


def test_screening_reads_the_active_terms_and_ignores_archived_ones(
    fresh_cache: MemoryStopWordCache,
) -> None:
    marker = uuid4().hex[:8]
    clear = seed_stop_word(f"знакомства{marker}")
    seed_stop_word(f"date{marker}", severity="ambiguous", language="en")
    archived = seed_stop_word(f"old{marker}")
    archive_stop_word(archived)

    clear_result = _screen(fresh_cache, f"Ищу ЗНАКОМСТВА{marker} сегодня")
    ambiguous = _screen(MemoryStopWordCache(), f"a date{marker}")
    archived_result = _screen(MemoryStopWordCache(), f"old{marker}")

    assert clear_result.verdict is ScreeningVerdict.CLEAR and clear_result.rule_code == "P19"
    assert [m.stop_word_id for m in clear_result.matches] == [clear]
    assert ambiguous.verdict is ScreeningVerdict.AMBIGUOUS
    assert archived_result.verdict is ScreeningVerdict.PASS


def test_a_display_name_with_a_clear_stop_word_is_refused_and_a_clean_one_passes(
    integration_client: TestClient, integration_settings: Any
) -> None:
    marker = f"zz{uuid4().hex[:8]}"
    seed_stop_word(marker, language="en")
    user = create_authenticated_user(integration_client, integration_settings)

    refused = integration_client.patch(
        "/v1/users/me/profile",
        headers=auth_headers(user.access_token),
        json={"display_name": f"Meet {marker} now"},
    )
    allowed = integration_client.patch(
        "/v1/users/me/profile",
        headers=auth_headers(user.access_token),
        json={"display_name": "Aigerim"},
    )

    body = assert_error_response(refused, status=422, error_code="DISPLAY_NAME_NOT_ALLOWED")
    assert "P19" in str(body)
    assert allowed.status_code == 200, allowed.text


def test_the_change_event_reloads_the_list_of_the_worker_process(
    integration_settings: Any, fresh_cache: MemoryStopWordCache
) -> None:
    marker = uuid4().hex[:8]
    first = seed_stop_word(f"alpha{marker}", language="en")
    assert _screen(fresh_cache, f"alpha{marker}").verdict is ScreeningVerdict.CLEAR
    archive_stop_word(first)
    seed_stop_word(f"beta{marker}", language="en")
    # The cache still holds the old list until the event arrives.
    assert _screen(fresh_cache, f"beta{marker}").verdict is ScreeningVerdict.PASS

    async def scenario() -> None:
        async with OutboxHarness(
            integration_settings,
            events=build_event_registry(),
            subscribers=build_subscribers(),
            jobs=build_module_jobs(),
        ) as harness:
            await harness.emit(
                uuid4(),
                name="reports.stop_word.changed",
                version=1,
                payload={
                    "stop_word_id": first,
                    "change": "archived",
                    "term": f"alpha{marker}",
                    "language": "en",
                    "severity": "clear",
                    "actor_staff_id": uuid4(),
                    "occurred_at": datetime.now(UTC),
                },
            )
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())

    assert _screen(fresh_cache, f"beta{marker}").verdict is ScreeningVerdict.CLEAR
    assert _screen(fresh_cache, f"alpha{marker}").verdict is ScreeningVerdict.PASS
