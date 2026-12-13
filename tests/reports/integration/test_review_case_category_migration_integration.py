"""Revision 0042: event review cases lose their category (founder decision of 2026-12-13)."""

import asyncio
from collections.abc import Generator
from typing import Any
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from tests.migration_helpers import alembic_config

pytestmark = pytest.mark.integration

BEFORE = "0041_drop_app_map_config"
REVISION = "0042_review_case_no_category"
_CATEGORIES = "SELECT concat_ws('|', kind, coalesce(category, '-')) FROM report_case ORDER BY 1"


def _run(database_url: str, statement: str) -> list[Any]:
    async def scenario() -> list[Any]:
        engine = create_async_engine(database_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
        try:
            async with engine.connect() as connection:
                result = await connection.execute(text(statement))
                return list(result.scalars()) if result.returns_rows else []
        finally:
            await engine.dispose()

    return asyncio.run(scenario())


def _case_insert(number: int, kind: str, category: str, source: str, reporter: str) -> str:
    return (
        "INSERT INTO report_case (id, case_number, kind, source, reporter_user_id, target_type, "
        "target_id, category, description, due_at, review_round) VALUES "
        f"('{uuid4()}', 'KZ-2026-{number:06d}', '{kind}', '{source}', {reporter}, 'event', "
        f"'{uuid4()}', '{category}', '{'x' * 20}', now(), "
        f"{1 if kind == 'event_review' else 'NULL'})"
    )


@pytest.fixture
def database_url(integration_settings: Any) -> Generator[str]:
    maintenance_url = integration_settings.database_url_async
    database_name = f"{integration_settings.database_name}_review_category"
    _run(maintenance_url, f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)')
    _run(maintenance_url, f'CREATE DATABASE "{database_name}"')
    url = (
        make_url(maintenance_url).set(database=database_name).render_as_string(hide_password=False)
    )
    try:
        command.upgrade(alembic_config(url), BEFORE)
        yield url
    finally:
        _run(maintenance_url, f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)')


def test_existing_review_cases_lose_their_category_and_get_it_back_on_downgrade(
    database_url: str,
) -> None:
    _run(database_url, _case_insert(1, "event_review", "r10", "system", "NULL"))
    _run(database_url, _case_insert(2, "report", "r1", "app", f"'{uuid4()}'"))

    command.upgrade(alembic_config(database_url), REVISION)
    assert _run(database_url, _CATEGORIES) == ["event_review|-", "report|r1"]

    command.downgrade(alembic_config(database_url), BEFORE)
    assert _run(database_url, _CATEGORIES) == ["event_review|r10", "report|r1"]
