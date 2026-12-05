import asyncio
import os
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.xdist_worker import apply_xdist_worker_resources

# An xdist worker points TEST_POSTGRES_DB, TEST_REDIS_DB and TEST_S3_BUCKET at its own stores
# before the mock environment reads them.
apply_xdist_worker_resources()

from tests.mock_environment import apply_mock_environment  # noqa: E402
from tests.reset_guards import (  # noqa: E402
    development_redis_database,
    redis_database_index,
    redis_reset_refusal,
)

apply_mock_environment()


def pytest_configure() -> None:
    pytest.register_assert_rewrite("tests.helpers")


def _integration_tests_enabled() -> bool:
    return os.environ.get("RUN_INTEGRATION_TESTS") == "1"


def _database_reset_allowed(database_name: str) -> bool:
    if os.environ.get("ALLOW_INTEGRATION_DB_RESET") == "1":
        return True
    return "test" in database_name.lower()


async def _assert_database_ready(database_url_async: str, connect_timeout: float) -> None:
    from app.core.database import create_engine

    engine = create_engine(database_url_async, connect_timeout=connect_timeout)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    finally:
        await engine.dispose()


async def _assert_redis_ready(redis_url: str) -> None:
    from redis.asyncio import Redis

    redis = Redis.from_url(redis_url, decode_responses=False)
    try:
        await redis.ping()
    finally:
        await redis.aclose()


async def _drop_schema(database_url_async: str, connect_timeout: float) -> None:
    from app.core.database import create_engine

    engine = create_engine(database_url_async, connect_timeout=connect_timeout)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
    finally:
        await engine.dispose()


def _build_schema(settings: Any, connect_timeout: int) -> None:
    """Clone the migrated template (tests/schema_template.py); without the right to create
    databases, migrate the test database itself from an empty schema."""
    import psycopg

    from tests.schema_template import rebuild_from_template

    try:
        rebuild_from_template(
            settings.database_url, settings.database_name, connect_timeout=connect_timeout
        )
    except psycopg.errors.InsufficientPrivilege:
        asyncio.run(_drop_schema(settings.database_url_async, settings.database_connect_timeout))
        _migrate_database_to_head()


def _migrate_database_to_head() -> None:
    from alembic import command

    from tests.migration_helpers import alembic_config

    command.upgrade(alembic_config(), "head")


REFERENCE_DATA_TABLES = frozenset(
    {
        "catalog_categories",
        "catalog_cities",
        "catalog_districts",
        "legal_document_versions",
        "legal_document_texts",
        "report_reply_template",
    }
)


def _reset_table_names() -> list[str]:
    from app.core.database import Base, load_model_metadata
    from migrations.third_party import THIRD_PARTY_TABLES

    load_model_metadata()
    # The job queue's tables are reset with the model tables: a job left by one test must not
    # run in the next one.
    # The catalog tables are reference data loaded by migrations (Almaty and its districts): they
    # keep their rows, and a test that adds a catalog row removes it again. The legal document
    # tables hold the seeded first versions the same way, and so do the
    # seeded report reply templates.
    return [
        *(
            table.name
            for table in Base.metadata.sorted_tables
            if table.name not in REFERENCE_DATA_TABLES
        ),
        *sorted(THIRD_PARTY_TABLES),
    ]


def _reset_statement(table_names: list[str]) -> str:
    """One round trip that empties every reset table and restarts the sequences tests used.

    DELETE of the few rows a test leaves is much cheaper than TRUNCATE, which replaces the files
    of every table and index. The replica role (superuser only) skips ordinary triggers: the
    audit tables refuse changes through triggers (migration 0014), and the foreign-key triggers
    are skipped too, so the order of the DELETEs does not matter. No kept reference table points
    at a reset one. Used sequences restart as TRUNCATE ... RESTART IDENTITY did.
    """
    deletes = "".join(f'DELETE FROM "{name}";' for name in table_names)
    return (
        "SET LOCAL session_replication_role = replica;"
        f"{deletes}"
        "DO $$ DECLARE used record; BEGIN "
        "FOR used IN SELECT schemaname, sequencename FROM pg_sequences "
        "WHERE schemaname = 'public' AND last_value IS NOT NULL LOOP "
        "EXECUTE format('ALTER SEQUENCE %I.%I RESTART', used.schemaname, used.sequencename); "
        "END LOOP; END $$;"
    )


class _StoreReset:
    """Empties the test database and Redis database before an integration test.

    It keeps one PostgreSQL and one Redis connection for the session instead of opening an
    engine per test.
    """

    def __init__(self, settings: Any) -> None:
        import psycopg
        from redis import Redis

        from tests.schema_template import sync_database_url

        self._statement = _reset_statement(_reset_table_names()).encode()
        self._connection = psycopg.connect(
            sync_database_url(settings.database_url),
            autocommit=True,
            connect_timeout=int(settings.database_connect_timeout),
        )
        self._redis = Redis.from_url(settings.redis_url, decode_responses=False)

    def __call__(self) -> None:
        with self._connection.transaction():
            self._connection.execute(self._statement)
        # flushdb also clears the `ratelimit:guest:*` counters: every TestClient request comes
        # from one peer IP, so each test starts with an empty guest limit.
        self._redis.flushdb()

    def close(self) -> None:
        self._connection.close()
        self._redis.close()


@pytest.fixture(scope="session")
def integration_settings() -> Any:
    if not _integration_tests_enabled():
        pytest.skip("Set RUN_INTEGRATION_TESTS=1 to run integration tests")

    from app.core.config import get_settings

    settings = get_settings()
    if not _database_reset_allowed(settings.database_name):
        pytest.skip(
            "Integration tests migrate and truncate database tables. Use a test database name "
            "or set ALLOW_INTEGRATION_DB_RESET=1 explicitly."
        )

    from tests.schema_template import ensure_database

    connect_timeout = int(settings.database_connect_timeout)
    try:
        ensure_database(
            settings.database_url, settings.database_name, connect_timeout=connect_timeout
        )
        asyncio.run(
            _assert_database_ready(
                settings.database_url_async,
                settings.database_connect_timeout,
            ),
        )
    except Exception as exc:
        pytest.fail(f"PostgreSQL integration database is not reachable: {exc}")

    try:
        asyncio.run(_assert_redis_ready(settings.redis_url))
    except Exception as exc:
        pytest.fail(f"Redis integration store is not reachable: {exc}")

    redis_refusal = redis_reset_refusal(
        redis_database_index(settings.redis_url),
        development_redis_database(),
    )
    if redis_refusal is not None:
        pytest.fail(redis_refusal)

    try:
        _build_schema(settings, connect_timeout)
    except Exception as exc:
        pytest.fail(f"Alembic could not build the integration schema from empty: {exc}")

    return settings


@pytest.fixture(autouse=True)
def _integration_database_ready(request: pytest.FixtureRequest) -> None:
    """Build the schema before the first integration test, even one that asks for no fixture.

    Some integration tests reach the database through helpers alone. Under pytest-xdist the first
    test a worker runs may be one of them, and the worker's database must be migrated by then.
    """
    if _integration_tests_enabled() and request.node.get_closest_marker("integration"):
        request.getfixturevalue("integration_settings")


@pytest.fixture(scope="session")
def _integration_store_reset(integration_settings: Any) -> Generator[_StoreReset]:
    reset = _StoreReset(integration_settings)
    try:
        yield reset
    finally:
        reset.close()


@pytest.fixture()
def integration_stores(_integration_store_reset: _StoreReset) -> None:
    """Empty the database and Redis once per test, however many fixtures ask for it."""
    _integration_store_reset()


@pytest.fixture()
def integration_session_maker(
    integration_settings: Any,
    integration_stores: None,
) -> Generator[async_sessionmaker[AsyncSession]]:
    from app.core.database import create_engine, create_session_maker

    engine = create_engine(
        integration_settings.database_url_async,
        connect_timeout=integration_settings.database_connect_timeout,
    )
    try:
        yield create_session_maker(engine)
    finally:
        asyncio.run(engine.dispose())


@pytest.fixture(scope="session")
def _integration_application(integration_settings: Any) -> Any:
    """Built once per session (per xdist worker); `integration_client` undoes test changes."""
    from app.core.dependencies import get_staff_password_hasher
    from app.main import create_app
    from tests.auth.staff_harness import cheap_password_hasher

    application = create_app()
    # Staff sign-ins hash with the cheapest bcrypt cost; production keeps BCRYPT_ROUNDS (a unit
    # test checks the wiring). The override is part of the baseline every test starts from.
    application.dependency_overrides[get_staff_password_hasher] = cheap_password_hasher
    return application


@pytest.fixture()
def integration_client(
    _integration_application: Any,
    integration_stores: None,
) -> Generator[TestClient]:
    from app.core.security import limiter
    from tests.integration_helpers import stub_storage_without_s3_store

    application = _integration_application
    limiter.reset()
    # Tests override dependencies, replace app.state items and add routes through `client.app`;
    # each test starts from the application as create_app() built it.
    dependency_overrides = dict(application.dependency_overrides)
    state = dict(application.state._state)
    routes = list(application.router.routes)
    openapi_schema = application.openapi_schema
    try:
        # A fresh TestClient runs the lifespan per test: its own engine, Redis client and store.
        with TestClient(application, raise_server_exceptions=False) as client:
            stub_storage_without_s3_store(application)
            yield client
    finally:
        application.dependency_overrides = dependency_overrides
        application.state._state.clear()
        application.state._state.update(state)
        application.router.routes[:] = routes
        application.openapi_schema = openapi_schema
