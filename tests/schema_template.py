"""Build the integration test database by cloning a migrated template.

Migrating an empty database to head takes about ten seconds, and every pytest session (every
xdist worker of a full run) used to pay it. The template `<database>_template` is migrated once
and labelled with a fingerprint of the migration sources (`migrations/`, `seed/`, `alembic.ini`);
a session clones it with `CREATE DATABASE ... TEMPLATE`, which takes well under a second. When a
migration or seed file changes, the next session rebuilds the template from empty, so the suite
still proves that the migrations build the schema. `tests/common/test_migrations_integration.py`
also migrates an empty database on every run.

Sessions that start together (the xdist workers) take a PostgreSQL advisory lock, so one of them
builds the template and the others wait and clone it.
"""

import hashlib
import re
from pathlib import Path
from urllib.parse import urlparse, urlunparse

PROJECT_ROOT = Path(__file__).resolve().parents[1]
MIGRATION_SOURCES = (PROJECT_ROOT / "migrations", PROJECT_ROOT / "seed")
_WORKER_SUFFIX = re.compile(r"_gw\d+$")
# Databases tests create next to their own as `<database>_<suffix>`. Names are matched exactly, so
# a worktree never drops another worktree's databases that only share a prefix.
DERIVED_DATABASE_SUFFIXES = (
    "app_configs_seed",
    "catalogs",
    "legal_seed",
    "migrations",
    "users_schema",
)


def migrations_fingerprint(sources: tuple[Path, ...] = MIGRATION_SOURCES) -> str:
    digest = hashlib.sha256()
    files = [PROJECT_ROOT / "alembic.ini"]
    for source in sources:
        files.extend(path for path in source.rglob("*") if path.is_file())
    for path in sorted(files):
        if "__pycache__" in path.parts:
            continue
        digest.update(str(path.relative_to(PROJECT_ROOT)).encode())
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return f"kezin-test-template {digest.hexdigest()}"


def template_name(database: str) -> str:
    """One template per worktree: the xdist workers' databases share their worktree's."""
    return f"{_WORKER_SUFFIX.sub('', database)}_template"


def sync_database_url(database_url: str, *, database: str | None = None) -> str:
    parsed = urlparse(database_url)._replace(scheme="postgresql")
    if database is not None:
        parsed = parsed._replace(path=f"/{database}")
    return urlunparse(parsed)


def ensure_database(database_url: str, database: str, *, connect_timeout: int) -> None:
    """Create the database when it is missing, so readiness checks can connect to it."""
    import psycopg
    from psycopg import sql

    with psycopg.connect(
        sync_database_url(database_url, database="postgres"),
        autocommit=True,
        connect_timeout=connect_timeout,
    ) as connection:
        if not _exists(connection, database):
            connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))


def rebuild_from_template(database_url: str, database: str, *, connect_timeout: int) -> None:
    """Replace `database` with a clone of the worktree's template, migrating the template first
    when the migration sources changed since it was built."""
    import psycopg
    from psycopg import sql

    template = template_name(database)
    fingerprint = migrations_fingerprint()
    with psycopg.connect(
        sync_database_url(database_url, database="postgres"),
        autocommit=True,
        connect_timeout=connect_timeout,
    ) as connection:
        connection.execute("SELECT pg_advisory_lock(hashtext(%s))", (template,))
        try:
            if _template_fingerprint(connection, template) != fingerprint:
                connection.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                        sql.Identifier(template)
                    )
                )
                connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(template)))
                _migrate_to_head(sync_database_url(database_url, database=template))
                connection.execute(
                    sql.SQL("COMMENT ON DATABASE {} IS {}").format(
                        sql.Identifier(template), sql.Literal(fingerprint)
                    )
                )
            connection.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database))
            )
            connection.execute(
                sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(
                    sql.Identifier(database), sql.Identifier(template)
                )
            )
        finally:
            connection.execute("SELECT pg_advisory_unlock(hashtext(%s))", (template,))


def _exists(connection: object, database: str) -> bool:
    row = connection.execute(  # type: ignore[attr-defined]
        "SELECT 1 FROM pg_database WHERE datname = %s", (database,)
    ).fetchone()
    return row is not None


def _template_fingerprint(connection: object, template: str) -> str | None:
    row = connection.execute(  # type: ignore[attr-defined]
        "SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = %s",
        (template,),
    ).fetchone()
    return None if row is None else row[0]


def _migrate_to_head(database_url: str) -> None:
    from alembic import command
    from sqlalchemy.engine import make_url

    from app.core.config import get_settings
    from tests.migration_helpers import alembic_config

    async_url = (
        make_url(database_url)
        .set(drivername=get_settings().postgres_async_scheme)
        .render_as_string(hide_password=False)
    )
    command.upgrade(alembic_config(async_url), "head")


def drop_databases(database_url: str, database: str, *, connect_timeout: int) -> list[str]:
    """Drop `database`, its template, the xdist workers' databases and the databases tests derive
    from them (DERIVED_DATABASE_SUFFIXES), which an interrupted run leaves behind."""
    import psycopg
    from psycopg import sql

    with psycopg.connect(
        sync_database_url(database_url, database="postgres"),
        autocommit=True,
        connect_timeout=connect_timeout,
    ) as connection:
        owned = re.compile(
            rf"{re.escape(database)}(_template|_gw\d+)?(_({'|'.join(DERIVED_DATABASE_SUFFIXES)}))?"
        )
        names = [
            row[0]
            for row in connection.execute("SELECT datname FROM pg_database").fetchall()
            if owned.fullmatch(row[0])
        ]
        for name in names:
            connection.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
            )
    return names


def main() -> None:
    """`python -m tests.schema_template drop`: used by `make test-drop`."""
    import sys

    from tests.mock_environment import apply_mock_environment

    if sys.argv[1:] != ["drop"]:
        raise SystemExit("usage: python -m tests.schema_template drop")
    apply_mock_environment()
    from app.core.config import get_settings

    settings = get_settings()
    for name in drop_databases(
        settings.database_url,
        settings.database_name,
        connect_timeout=int(settings.database_connect_timeout),
    ):
        print(f"dropped database {name}")


if __name__ == "__main__":
    main()
