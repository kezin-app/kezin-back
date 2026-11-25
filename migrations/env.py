import asyncio
import logging
from collections.abc import Callable, Iterable
from functools import cache
from typing import Any

from alembic import context
from alembic.operations.ops import MigrationScript
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from geoalchemy2 import alembic_helpers
from sqlalchemy import Connection, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.core.database import Base, load_model_metadata
from app.core.logging import configure_logging
from migrations.revision_ids import next_revision_id
from migrations.third_party import THIRD_PARTY_TABLES

_EXTENSION_OWNED_RELATIONS = text(
    """
    SELECT namespace.nspname, relation.relname, pg_table_is_visible(relation.oid)
    FROM pg_depend AS dependency
    JOIN pg_class AS relation ON relation.oid = dependency.objid
    JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
    WHERE dependency.classid = 'pg_class'::regclass
      AND dependency.refclassid = 'pg_extension'::regclass
      AND dependency.deptype = 'e'
    """
)

logger = logging.getLogger("alembic.env")

config = context.config

load_model_metadata()
target_metadata = Base.metadata


def _database_url() -> str:
    return config.attributes.get("database_url") or get_settings().database_url_async


def _include_object_for(connection: Connection) -> Callable[..., bool]:
    @cache
    def extension_owned_relations() -> frozenset[tuple[str | None, str]]:
        owned: set[tuple[str | None, str]] = set()
        for schema, name, is_visible in connection.execute(_EXTENSION_OWNED_RELATIONS):
            owned.add((schema, name))
            if is_visible:
                owned.add((None, name))
        return frozenset(owned)

    def include_object(
        schema_object: Any,
        name: str | None,
        object_type: str,
        reflected: bool,
        compare_to: Any,
    ) -> bool:
        if object_type != "table" or not reflected or compare_to is not None or name is None:
            return True
        if schema_object.schema is None and name in THIRD_PARTY_TABLES:
            return False
        return (schema_object.schema, name) not in extension_owned_relations()

    return include_object


def _is_cli_autogenerate() -> bool:
    return bool(getattr(config.cmd_opts, "autogenerate", False))


def _process_revision_directives(
    migration_context: MigrationContext,
    revision: str | Iterable[str | None] | Iterable[str],
    directives: list[MigrationScript],
) -> None:
    script = directives[0]
    alembic_helpers.writer(migration_context, revision, directives)
    if _is_cli_autogenerate() and script.upgrade_ops is not None and script.upgrade_ops.is_empty():
        logger.info("No schema changes detected; no revision file written.")
        directives[:] = []
        return
    current_head = ScriptDirectory.from_config(config).get_current_head()
    script.rev_id = next_revision_id(current_head, script.message)


def _run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_server_default=True,
        include_object=_include_object_for(connection),
        render_item=alembic_helpers.render_item,
        process_revision_directives=_process_revision_directives,
    )
    with context.begin_transaction():
        context.run_migrations()


async def _run_migrations_online() -> None:
    engine = create_async_engine(_database_url(), poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(_run_migrations)
    finally:
        await engine.dispose()


def _run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_item=alembic_helpers.render_item,
    )
    with context.begin_transaction():
        context.run_migrations()


if config.attributes.get("configure_logging", True):
    configure_logging(get_settings().log_level)

if context.is_offline_mode():
    _run_migrations_offline()
else:
    asyncio.run(_run_migrations_online())
