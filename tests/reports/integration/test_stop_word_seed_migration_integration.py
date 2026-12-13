"""Revision 0043: the starter stop-word seed (BRQ-04 R11; rule P19)."""

import asyncio
import json
from collections.abc import Generator
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from tests.migration_helpers import alembic_config

pytestmark = pytest.mark.integration

BEFORE = "0042_review_case_no_category"
REVISION = "0043_reports_stop_word_seed"
SEED_FILE = Path(__file__).resolve().parents[3] / "seed" / "reports" / "stop_words.json"
_NIL = "00000000-0000-0000-0000-000000000000"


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


def _insert(term: str, language: str, severity: str, *, archived: bool = False) -> str:
    return (
        "INSERT INTO stop_word (id, term, normalized_term, language, severity, "
        f"added_by_staff_id, archived_at) VALUES ('{uuid4()}', '{term}', '{term}', "
        f"'{language}', '{severity}', '{uuid4()}', {'now()' if archived else 'NULL'})"
    )


def _rows(term: str) -> str:
    return (
        "SELECT concat_ws('|', language, severity, (archived_at IS NULL)::text, "
        f"(added_by_staff_id = '{_NIL}')::text) FROM stop_word WHERE normalized_term = '{term}'"
    )


@pytest.fixture
def database_url(integration_settings: Any) -> Generator[str]:
    maintenance_url = integration_settings.database_url_async
    database_name = f"{integration_settings.database_name}_stop_word_seed"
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


def test_the_seed_keeps_staff_terms_and_the_downgrade_keeps_changed_rows(
    database_url: str,
) -> None:
    total = len(json.loads(SEED_FILE.read_text(encoding="utf-8")))
    count = "SELECT count(*) FROM stop_word"
    # Staff already hold one seed term as their own, archived another and added a third in a
    # different language than the seed's.
    _run(database_url, _insert("секс", "ru", "clear"))
    _run(database_url, _insert("эскорт", "ru", "ambiguous", archived=True))
    _run(database_url, _insert("sex for money", "ru", "ambiguous"))

    command.upgrade(alembic_config(database_url), REVISION)

    assert _run(database_url, count) == [total]
    assert _run(database_url, _rows("секс")) == ["ru|clear|true|false"]
    assert _run(database_url, _rows("эскорт")) == ["ru|ambiguous|false|false"]
    assert _run(database_url, _rows("sex for money")) == ["ru|ambiguous|true|false"]
    assert _run(database_url, _rows("sexual services")) == ["en|clear|true|true"]

    _run(
        database_url,
        f"UPDATE stop_word SET updated_by_staff_id = '{uuid4()}', updated_at = now() "
        "WHERE normalized_term = 'dating'",
    )
    command.downgrade(alembic_config(database_url), BEFORE)
    assert _run(database_url, count) == [4]

    command.upgrade(alembic_config(database_url), REVISION)
    assert _run(database_url, count) == [total]
