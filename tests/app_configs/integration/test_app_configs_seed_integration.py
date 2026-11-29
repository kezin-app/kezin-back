"""The app_configs migrations on an empty database: schema, seed rows, idempotency, checks."""

import asyncio
from collections.abc import Generator
from datetime import date
from typing import Any

import pytest
from alembic import command
from sqlalchemy import make_url, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from tests.migration_helpers import alembic_config

pytestmark = pytest.mark.integration


def _run(database_url: str, statement: str) -> list[Any]:
    async def scenario() -> list[Any]:
        engine = create_async_engine(database_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
        try:
            async with engine.connect() as connection:
                result = await connection.execute(text(statement))
                return [tuple(row) for row in result] if result.returns_rows else []
        finally:
            await engine.dispose()

    return asyncio.run(scenario())


@pytest.fixture()
def migrated_database_url(integration_settings: Any) -> Generator[str]:
    maintenance_url = integration_settings.database_url_async
    name = f"{integration_settings.database_name}_app_configs_seed"
    _run(maintenance_url, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    _run(maintenance_url, f'CREATE DATABASE "{name}"')
    url = make_url(maintenance_url).set(database=name).render_as_string(hide_password=False)
    try:
        command.upgrade(alembic_config(url), "head")
        yield url
    finally:
        _run(maintenance_url, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def test_seed_loads_versions_map_parameter_and_maintenance_row(migrated_database_url: str) -> None:
    versions = _run(
        migrated_database_url,
        "SELECT platform, latest_version, minimum_version, store_url FROM app_versions "
        "ORDER BY platform",
    )
    assert versions == [
        ("android", "1.0.0", "1.0.0", None),
        ("ios", "1.0.0", "1.0.0", None),
        ("web", "1.0.0", "1.0.0", None),
    ]
    map_rows = _run(
        migrated_database_url,
        "SELECT tile_url_template, attribution_text, min_zoom, max_zoom, "
        "default_center_lat::text, default_center_lng::text FROM app_map_config",
    )
    assert map_rows == [
        (
            "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
            "© OpenStreetMap contributors",
            0,
            19,
            "43.236392",
            "76.945728",
        )
    ]
    assert _run(
        migrated_database_url,
        "SELECT key, value_type, bool_value, int_value FROM app_parameters",
    ) == [("events.pilot_pre_review_enabled", "bool", True, None)]
    assert _run(
        migrated_database_url, "SELECT id, starts_at, ends_at FROM app_maintenance_window"
    ) == [(1, None, None)]


def test_seed_loads_fixed_date_holidays_for_2026_and_2027(migrated_database_url: str) -> None:
    rows = _run(
        migrated_database_url,
        "SELECT day, is_working_day FROM app_working_calendar ORDER BY day",
    )
    days = {row[0] for row in rows}
    assert date(2026, 1, 1) in days
    assert date(2027, 12, 16) in days
    assert all(row[1] is False for row in rows)
    assert all(day.year in (2026, 2027) for day in days)


def test_seed_revision_is_idempotent(migrated_database_url: str) -> None:
    config = alembic_config(migrated_database_url)
    before = _run(migrated_database_url, "SELECT count(*) FROM app_working_calendar")

    command.downgrade(config, "0017_app_configs_schema")
    command.upgrade(config, "head")
    command.downgrade(config, "0016_catalogs_seed_categories")
    command.upgrade(config, "head")

    assert _run(migrated_database_url, "SELECT count(*) FROM app_working_calendar") == before


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO app_map_config (id, tile_url_template, attribution_text, attribution_url, "
        "min_zoom, max_zoom, default_center_lat, default_center_lng) "
        "VALUES (2, 'x', 'x', 'x', 0, 1, 0, 0)",
        "INSERT INTO app_versions (platform, latest_version, minimum_version) "
        "VALUES ('web2', '1.0.0', '1.0.0')",
        "INSERT INTO app_versions (platform, latest_version, minimum_version) "
        "VALUES ('desktop', '1.0', '1.0.0')",
        "INSERT INTO app_parameters (key, value_type, bool_value, int_value, description) "
        "VALUES ('x.y', 'bool', true, 3, 'd')",
        "INSERT INTO app_parameters (key, value_type, description) VALUES ('x.z', 'int', 'd')",
        "UPDATE app_maintenance_window SET starts_at = now()",
        "UPDATE app_maintenance_window SET starts_at = now(), ends_at = now()",
        "UPDATE app_map_config SET min_zoom = 20, max_zoom = 10",
    ],
)
def test_schema_checks_reject_invalid_rows(migrated_database_url: str, statement: str) -> None:
    with pytest.raises(IntegrityError):
        _run(migrated_database_url, statement)
