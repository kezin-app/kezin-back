import asyncio
import sys
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from tests.table_ownership import (
    CROSS_OWNER_FOREIGN_KEY_ALLOWLIST,
    MIGRATION_BOOKKEEPING_TABLES,
    THIRD_PARTY_SCHEMA_TABLES,
    ForeignKeyColumn,
    cross_owner_foreign_keys,
    describe_foreign_keys,
    extension_owned_tables,
    reflected_foreign_keys,
    reflected_tables,
    table_owners,
    unknown_tables,
)

pytestmark = pytest.mark.integration


@dataclass(frozen=True)
class MigratedSchema:
    tables: set[str]
    ignored_tables: set[str]
    foreign_keys: set[ForeignKeyColumn]


def _read_schema(connection: Connection) -> MigratedSchema:
    ignored_tables = (
        extension_owned_tables(connection)
        | MIGRATION_BOOKKEEPING_TABLES
        | THIRD_PARTY_SCHEMA_TABLES
    )
    return MigratedSchema(
        tables=reflected_tables(connection),
        ignored_tables=ignored_tables,
        foreign_keys={
            foreign_key
            for foreign_key in reflected_foreign_keys(connection)
            if foreign_key.table not in ignored_tables
        },
    )


def _migrated_schema(database_url: str) -> MigratedSchema:
    async def scenario() -> MigratedSchema:
        engine = create_async_engine(database_url, poolclass=NullPool)
        try:
            async with engine.connect() as connection:
                return await connection.run_sync(_read_schema)
        finally:
            await engine.dispose()

    return asyncio.run(scenario())


def _model_table_owners() -> dict[str, str]:
    from app.core.database import Base, load_model_metadata

    load_model_metadata()
    return table_owners(Base.metadata, Base.registry, sys.modules)


def test_every_migrated_table_is_known_to_the_models(integration_settings: Any) -> None:
    owners = _model_table_owners()
    schema = _migrated_schema(integration_settings.database_url_async)

    assert MIGRATION_BOOKKEEPING_TABLES <= schema.tables
    assert "spatial_ref_sys" in schema.ignored_tables
    assert THIRD_PARTY_SCHEMA_TABLES <= schema.tables
    assert unknown_tables(schema.tables, owners, schema.ignored_tables) == []


def test_migrated_schema_has_no_unlisted_foreign_key_between_owners(
    integration_settings: Any,
) -> None:
    owners = _model_table_owners()
    foreign_keys = _migrated_schema(integration_settings.database_url_async).foreign_keys

    crossing = cross_owner_foreign_keys(foreign_keys, owners)

    assert describe_foreign_keys(crossing - CROSS_OWNER_FOREIGN_KEY_ALLOWLIST, owners) == []


def test_every_allowlisted_foreign_key_still_crosses_owners_in_the_migrated_schema(
    integration_settings: Any,
) -> None:
    owners = _model_table_owners()
    foreign_keys = _migrated_schema(integration_settings.database_url_async).foreign_keys

    crossing = cross_owner_foreign_keys(foreign_keys, owners)

    assert describe_foreign_keys(CROSS_OWNER_FOREIGN_KEY_ALLOWLIST - crossing, owners) == []


def test_migrated_schema_keeps_the_foreign_key_inside_the_auth_module(
    integration_settings: Any,
) -> None:
    owners = _model_table_owners()
    foreign_keys = _migrated_schema(integration_settings.database_url_async).foreign_keys
    same_owner = ForeignKeyColumn("user_sessions", "user_device_id", "user_devices", "id")

    assert same_owner in foreign_keys
    assert same_owner not in cross_owner_foreign_keys(foreign_keys, owners)
