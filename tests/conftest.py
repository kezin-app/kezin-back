import asyncio
import os
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.mock_environment import apply_mock_environment
from tests.reset_guards import (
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


async def _reset_redis(redis_url: str) -> None:
    from redis.asyncio import Redis

    redis = Redis.from_url(redis_url, decode_responses=False)
    try:
        await redis.flushdb()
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


async def _truncate_tables(database_url_async: str, connect_timeout: float) -> None:
    from app.core.database import Base, create_engine, load_model_metadata
    from migrations.third_party import THIRD_PARTY_TABLES

    load_model_metadata()
    # The job queue's tables are reset with the model tables: a job left by one test must not
    # run in the next one.
    # The catalog tables are reference data loaded by migrations (Almaty and its districts): they
    # keep their rows, and a test that adds a catalog row removes it again. The legal document
    # tables hold the seeded first versions the same way, and so do the
    # seeded report reply templates.
    table_names = ", ".join(
        f'"{name}"'
        for name in [
            *(
                table.name
                for table in Base.metadata.sorted_tables
                if table.name not in REFERENCE_DATA_TABLES
            ),
            *sorted(THIRD_PARTY_TABLES),
        ]
    )
    engine = create_engine(database_url_async, connect_timeout=connect_timeout)
    try:
        async with engine.begin() as conn:
            # The audit tables refuse TRUNCATE through triggers (migration 0014); the replica
            # role (superuser only) skips them so the harness can still reset the database.
            await conn.execute(text("SET LOCAL session_replication_role = replica"))
            await conn.execute(text(f"TRUNCATE TABLE {table_names} RESTART IDENTITY CASCADE"))
    finally:
        await engine.dispose()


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

    try:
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
        asyncio.run(_drop_schema(settings.database_url_async, settings.database_connect_timeout))
        _migrate_database_to_head()
    except Exception as exc:
        pytest.fail(f"Alembic could not build the integration schema from empty: {exc}")

    return settings


@pytest.fixture()
def integration_session_maker(
    integration_settings: Any,
) -> Generator[async_sessionmaker[AsyncSession]]:
    from app.core.database import create_engine, create_session_maker

    asyncio.run(
        _truncate_tables(
            integration_settings.database_url_async,
            integration_settings.database_connect_timeout,
        ),
    )
    asyncio.run(_reset_redis(integration_settings.redis_url))
    engine = create_engine(
        integration_settings.database_url_async,
        connect_timeout=integration_settings.database_connect_timeout,
    )
    try:
        yield create_session_maker(engine)
    finally:
        asyncio.run(engine.dispose())


@pytest.fixture()
def integration_client(integration_settings: Any) -> Generator[TestClient]:
    from app.core.security import limiter
    from app.main import create_app
    from tests.integration_helpers import stub_storage_without_s3_store

    asyncio.run(
        _truncate_tables(
            integration_settings.database_url_async,
            integration_settings.database_connect_timeout,
        ),
    )
    # flushdb also clears the `ratelimit:guest:*` counters: every TestClient request comes from
    # one peer IP, so each test starts with an empty guest limit.
    asyncio.run(_reset_redis(integration_settings.redis_url))
    limiter.reset()
    application = create_app()
    with TestClient(application, raise_server_exceptions=False) as client:
        stub_storage_without_s3_store(application)
        yield client
