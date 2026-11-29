"""The legal_documents migrations on an empty database: schema constraints and the first-version
seed (story 6-1)."""

import asyncio
from collections.abc import Generator
from datetime import UTC, datetime
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

import pytest
from alembic import command
from sqlalchemy import make_url, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from tests.migration_helpers import alembic_config

pytestmark = pytest.mark.integration

SCHEMA = "0019_legal_documents_schema"
BEFORE = "0018_app_configs_seed"
TYPES = 8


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
    name = f"{integration_settings.database_name}_legal_seed"
    _run(maintenance_url, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    _run(maintenance_url, f'CREATE DATABASE "{name}"')
    url = make_url(maintenance_url).set(database=name).render_as_string(hide_password=False)
    try:
        command.upgrade(alembic_config(url), "head")
        yield url
    finally:
        _run(maintenance_url, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def test_every_type_has_an_effective_version_1_0_with_three_texts(
    migrated_database_url: str,
) -> None:
    versions = _run(
        migrated_database_url,
        "SELECT document_type, version, status, requires_reconsent, effective_at, created_by "
        "FROM legal_document_versions ORDER BY document_type",
    )

    assert len(versions) == TYPES
    for _, version, status, requires_reconsent, effective_at, created_by in versions:
        assert (version, status, requires_reconsent) == ("1.0", "effective", False)
        assert effective_at == datetime(2026, 10, 31, 19, 0, tzinfo=UTC)
        assert created_by == UUID(int=0)
    counts = _run(
        migrated_database_url,
        "SELECT count(*), count(DISTINCT version_id) FROM legal_document_texts",
    )
    assert counts == [(TYPES * 3, TYPES)]


def test_text_ids_are_stable_and_authority_follows_the_language(migrated_database_url: str) -> None:
    rows = _run(
        migrated_database_url,
        "SELECT t.id, t.language, t.is_authoritative FROM legal_document_texts t "
        "JOIN legal_document_versions v ON v.id = t.version_id "
        "WHERE v.document_type = 'terms_of_service'",
    )

    ids = {language: (text_id, authoritative) for text_id, language, authoritative in rows}
    assert ids["kk"] == (uuid5(NAMESPACE_URL, "kezin:legal:terms_of_service:1.0:kk"), True)
    assert ids["ru"][1] is True
    assert ids["en"][1] is False


def test_rerunning_the_seed_revision_changes_nothing(migrated_database_url: str) -> None:
    config = alembic_config(migrated_database_url)
    before = _run(migrated_database_url, "SELECT count(*) FROM legal_document_texts")

    command.downgrade(config, SCHEMA)
    assert _run(migrated_database_url, "SELECT count(*) FROM legal_document_versions") == [(0,)]
    command.upgrade(config, "head")

    assert _run(migrated_database_url, "SELECT count(*) FROM legal_document_texts") == before


_NEW_VERSION = (
    "INSERT INTO legal_document_versions (id, document_type, version, status, effective_at, "
    "created_by) VALUES (gen_random_uuid(), '{kind}', '{version}', '{status}', {effective}, "
    "gen_random_uuid())"
)


@pytest.mark.parametrize(
    ("statement", "constraint"),
    [
        (
            _NEW_VERSION.format(
                kind="privacy_policy", version="1.0", status="draft", effective="NULL"
            ),
            "uq_legal_document_versions_type_version",
        ),
        (
            _NEW_VERSION.format(
                kind="privacy_policy", version="2.0", status="effective", effective="now()"
            ),
            "uq_legal_document_versions_effective",
        ),
        (
            _NEW_VERSION.format(kind="nope", version="2.0", status="draft", effective="NULL"),
            "ck_legal_document_versions_document_type",
        ),
        (
            _NEW_VERSION.format(
                kind="privacy_policy", version="2", status="draft", effective="NULL"
            ),
            "ck_legal_document_versions_version",
        ),
        (
            _NEW_VERSION.format(
                kind="privacy_policy", version="2.0", status="announced", effective="NULL"
            ),
            "ck_legal_document_versions_effective_at_set",
        ),
        (
            _NEW_VERSION.format(
                kind="privacy_policy", version="2.0", status="old", effective="now()"
            ),
            "ck_legal_document_versions_status",
        ),
    ],
)
def test_version_constraints_reject_invalid_rows(
    migrated_database_url: str, statement: str, constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=constraint):
        _run(migrated_database_url, statement)


def test_only_one_announced_version_per_type_and_one_text_per_language(
    migrated_database_url: str,
) -> None:
    announce = _NEW_VERSION.format(
        kind="privacy_policy", version="1.1", status="announced", effective="now()"
    )
    _run(migrated_database_url, announce)
    with pytest.raises(IntegrityError, match="uq_legal_document_versions_announced"):
        _run(migrated_database_url, announce.replace("'1.1'", "'1.2'"))
    with pytest.raises(IntegrityError, match="uq_legal_document_texts_version_language"):
        _run(
            migrated_database_url,
            "INSERT INTO legal_document_texts (id, version_id, language, title, summary, body) "
            "SELECT gen_random_uuid(), version_id, language, 't', 's', 'b' "
            "FROM legal_document_texts LIMIT 1",
        )
