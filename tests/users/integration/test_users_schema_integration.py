import asyncio
from collections.abc import Generator, Mapping
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from alembic import command
from sqlalchemy import make_url, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.modules.users.infrastructure.integrations.weekday_working_day_calendar_reader import (
    WeekdayWorkingDayCalendarReader,
)
from tests.integration_helpers import SEED_CITY_ID
from tests.migration_helpers import BEFORE_USERS_RETIREMENT, alembic_config

pytestmark = pytest.mark.integration

BEFORE_USERS_SCHEMA = "0009_drop_template_auth_tables"
USERS_SCHEMA = "0010_users_schema"
BEFORE_RETIREMENT = BEFORE_USERS_RETIREMENT
RETIREMENT = "0013_users_template_retirement"
USERS_TABLES = {
    "user_account_holds",
    "user_consent_records",
    "user_acknowledgments",
    "user_identity_flags",
    "user_age_reviews",
    "user_deletions",
    "user_legal_holds",
    "user_data_exports",
}
USERS_INDEXES = {
    "ix_users_status",
    "ix_users_role",
    "ix_users_deletion_due",
    "ix_users_display_name_trgm",
    "ix_account_holds_active",
    "uq_user_account_holds_kind_source_ref",
    "uq_user_account_holds_merge_user",
    "ix_user_consent_records_current",
    "uq_user_acknowledgments_version",
    "ix_user_identity_flags_hash_until",
    "uq_user_deletions_open_user",
    "ix_user_data_exports_user_requested",
}
FOREIGN_KEYS = """
    SELECT relation.relname, referred.relname
    FROM pg_constraint AS key
    JOIN pg_class AS relation ON relation.oid = key.conrelid
    JOIN pg_class AS referred ON referred.oid = key.confrelid
    WHERE key.contype = 'f' AND relation.relname = ANY(:tables)
"""
NOW = datetime(2026, 11, 26, 9, 0, tzinfo=UTC)


async def _execute(
    database_url: str, statement: str, parameters: Mapping[str, Any] | None = None
) -> list[Any]:
    engine = create_async_engine(database_url, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            result = await connection.execute(text(statement), dict(parameters or {}))
            return [tuple(row) for row in result] if result.returns_rows else []
    finally:
        await engine.dispose()


def _query(database_url: str, statement: str, **parameters: Any) -> list[Any]:
    return asyncio.run(_execute(database_url, statement, parameters))


def _autocommit(database_url: str, statement: str) -> None:
    async def scenario() -> None:
        engine = create_async_engine(database_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
        try:
            async with engine.connect() as connection:
                await connection.execute(text(statement))
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.fixture()
def empty_database_url(integration_settings: Any) -> Generator[str]:
    maintenance_url = integration_settings.database_url_async
    database_name = f"{integration_settings.database_name}_users_schema"
    _autocommit(maintenance_url, f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)')
    _autocommit(maintenance_url, f'CREATE DATABASE "{database_name}"')
    try:
        yield (
            make_url(maintenance_url)
            .set(database=database_name)
            .render_as_string(hide_password=False)
        )
    finally:
        _autocommit(maintenance_url, f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)')


def _seed_template_user(
    database_url: str,
    *,
    status: str,
    role: str = "user",
    full_name: str | None = None,
    language: str | None = None,
) -> UUID:
    user_id = uuid4()
    _query(
        database_url,
        "INSERT INTO users (id, email, role, status, authorization_version, is_verified, "
        "created_at) VALUES (:id, :email, :role, :status, 3, true, :now)",
        id=user_id,
        email=f"{user_id.hex}@seed.invalid",
        role=role,
        status=status,
        now=NOW,
    )
    if full_name is not None:
        _query(
            database_url,
            "INSERT INTO user_profiles (user_id, full_name, created_at, updated_at) "
            "VALUES (:id, :full_name, :now, :now)",
            id=user_id,
            full_name=full_name,
            now=NOW,
        )
    if language is not None:
        _query(
            database_url,
            "INSERT INTO user_preferences (user_id, language, theme, push_notifications_enabled, "
            "email_notifications_enabled, marketing_notifications_enabled, created_at, "
            "updated_at) VALUES (:id, :language, 'system', true, true, false, :now, :now)",
            id=user_id,
            language=language,
            now=NOW,
        )
    return user_id


def _user(database_url: str, user_id: UUID) -> dict[str, Any]:
    columns = (
        "status, status_until, status_reason_code, status_case_id, authorization_version, "
        "display_name, interface_language, effective_language, deletion_requested_at, "
        "deletion_due_on, deleted_at, email, updated_at"
    )
    rows = _query(database_url, f"SELECT {columns} FROM users WHERE id = :id", id=user_id)
    return dict(zip([name.strip() for name in columns.split(",")], rows[0], strict=True))


def _holds(database_url: str, user_id: UUID) -> list[tuple[Any, ...]]:
    return _query(
        database_url,
        "SELECT kind, source, source_ref, reason_code, released_at FROM user_account_holds "
        "WHERE user_id = :id",
        id=user_id,
    )


def test_an_empty_database_gets_the_full_users_schema_without_drift(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)

    command.upgrade(config, "head")

    tables = {row[0] for row in _query(empty_database_url, "SELECT tablename FROM pg_tables")}
    indexes = {row[0] for row in _query(empty_database_url, "SELECT indexname FROM pg_indexes")}
    assert USERS_TABLES | {"users"} <= tables
    assert {"user_profiles", "user_preferences"}.isdisjoint(tables)
    assert USERS_INDEXES <= indexes
    assert _query(empty_database_url, "SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'")
    assert _query(
        empty_database_url,
        "SELECT convalidated FROM pg_constraint WHERE conname = 'ck_users_app_profile'",
    ) == [(True,)]
    _autocommit(empty_database_url, "CREATE EXTENSION postgis_topology")
    command.check(config)


def test_every_users_foreign_key_points_inside_the_users_module(
    empty_database_url: str,
) -> None:
    command.upgrade(alembic_config(empty_database_url), "head")

    keys = set(_query(empty_database_url, FOREIGN_KEYS, tables=sorted(USERS_TABLES)))

    assert keys == {
        ("user_account_holds", "users"),
        ("user_consent_records", "users"),
        ("user_acknowledgments", "users"),
        ("user_deletions", "users"),
        ("user_legal_holds", "users"),
        ("user_data_exports", "users"),
        ("user_age_reviews", "user_identity_flags"),
    }


def test_template_rows_are_migrated_to_holds_and_the_derived_status(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, BEFORE_USERS_SCHEMA)
    active = _seed_template_user(
        empty_database_url, status="active", full_name="   " + "A" * 45, language="kk"
    )
    blocked = _seed_template_user(empty_database_url, status="blocked", role="admin")
    pending = _seed_template_user(
        empty_database_url, status="deletion_requested", full_name="Aliya" + " " * 35 + "Nurlan"
    )
    deleted = _seed_template_user(empty_database_url, status="deleted", full_name="   ")

    command.upgrade(config, USERS_SCHEMA)

    active_row = _user(empty_database_url, active)
    assert active_row["status"] == "active"
    assert active_row["display_name"] == "A" * 40
    assert (active_row["interface_language"], active_row["effective_language"]) == ("kk", "kk")
    assert active_row["authorization_version"] == 3
    assert active_row["updated_at"] is not None
    assert _holds(empty_database_url, active) == []

    blocked_row = _user(empty_database_url, blocked)
    assert blocked_row["status"] == "banned"
    assert blocked_row["status_reason_code"] == "template_migration"
    assert blocked_row["status_until"] is None
    assert blocked_row["authorization_version"] == 3
    assert (blocked_row["interface_language"], blocked_row["effective_language"]) == (
        "system",
        "ru",
    )
    assert _holds(empty_database_url, blocked) == [
        ("ban", "staff", None, "template_migration", None)
    ]

    pending_row = _user(empty_database_url, pending)
    deletions = _query(
        empty_database_url,
        "SELECT id, source, reason, status, requested_at, verified_at, sign_in_blocked_at, "
        "due_on FROM user_deletions WHERE user_id = :id",
        id=pending,
    )
    assert len(deletions) == 1
    deletion_id, source, reason, status, requested_at, verified_at, blocked_at, due_on = deletions[
        0
    ]
    expected_due = asyncio.run(
        WeekdayWorkingDayCalendarReader().add_working_days(requested_at, 15)
    ).date()
    assert (source, reason, status) == ("user", "user_request", "sign_in_blocked")
    assert verified_at == requested_at == blocked_at
    assert due_on == expected_due
    assert _holds(empty_database_url, pending) == [("deletion", "user", deletion_id, None, None)]
    assert pending_row["status"] == "deletion_requested"
    assert pending_row["display_name"] == "Aliya"
    assert pending_row["deletion_requested_at"] == requested_at
    assert pending_row["deletion_due_on"] == expected_due

    deleted_row = _user(empty_database_url, deleted)
    assert deleted_row["status"] == "deleted"
    assert deleted_row["deleted_at"] is not None
    assert deleted_row["display_name"] is None
    assert _holds(empty_database_url, deleted) == []


def test_the_app_profile_check_holds_for_new_role_user_rows_only(
    empty_database_url: str,
) -> None:
    command.upgrade(alembic_config(empty_database_url), "head")
    insert = (
        "INSERT INTO users (id, role, status, authorization_version, created_at, "
        "updated_at, effective_language, display_name, date_of_birth, city_id) VALUES "
        "(:id, :role, 'active', 1, now(), now(), 'ru', :name, :birth, :city)"
    )
    staff_id, profile_id = uuid4(), uuid4()

    _query(
        empty_database_url, insert, id=staff_id, role="moderator", name=None, birth=None, city=None
    )
    _query(
        empty_database_url,
        insert,
        id=profile_id,
        role="user",
        name="Aliya",
        birth=date(1995, 5, 17),
        city=SEED_CITY_ID,
    )
    with pytest.raises(IntegrityError, match="ck_users_app_profile"):
        _query(
            empty_database_url, insert, id=uuid4(), role="user", name=None, birth=None, city=None
        )

    assert _query(
        empty_database_url,
        "SELECT count(*) FROM users WHERE id = ANY(:ids)",
        ids=[staff_id, profile_id],
    ) == [(2,)]


def test_contract_enum_values_are_checked(empty_database_url: str) -> None:
    command.upgrade(alembic_config(empty_database_url), "head")
    moderator_id = _seed_contract_staff(empty_database_url)

    with pytest.raises(IntegrityError, match="ck_users_status"):
        _query(
            empty_database_url,
            "UPDATE users SET status = 'blocked' WHERE id = :id",
            id=moderator_id,
        )


def _seed_contract_staff(database_url: str) -> UUID:
    staff_id = uuid4()
    _query(
        database_url,
        "INSERT INTO users (id, role, created_at, updated_at, effective_language) "
        "VALUES (:id, 'moderator', now(), now(), 'ru')",
        id=staff_id,
    )
    return staff_id


def test_the_users_schema_downgrade_restores_the_template_schema_and_values(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, BEFORE_USERS_SCHEMA)
    blocked = _seed_template_user(empty_database_url, status="blocked")
    command.upgrade(config, BEFORE_RETIREMENT)
    moderator = _seed_template_staff(empty_database_url)

    command.downgrade(config, BEFORE_USERS_SCHEMA)

    tables = {row[0] for row in _query(empty_database_url, "SELECT tablename FROM pg_tables")}
    assert USERS_TABLES.isdisjoint(tables)
    assert _query(empty_database_url, "SELECT status FROM users WHERE id = :id", id=blocked) == [
        ("blocked",)
    ]
    assert _query(
        empty_database_url, "SELECT role, email FROM users WHERE id = :id", id=moderator
    ) == [("user", f"user-{moderator}@users.invalid")]

    command.upgrade(config, BEFORE_RETIREMENT)

    assert _query(empty_database_url, "SELECT status FROM users WHERE id = :id", id=blocked) == [
        ("banned",)
    ]


def _seed_template_staff(database_url: str, role: str = "moderator") -> UUID:
    """A staff row at revision 0012 (the template columns still exist)."""
    staff_id = uuid4()
    _query(
        database_url,
        "INSERT INTO users (id, role, is_verified, created_at, updated_at, effective_language) "
        "VALUES (:id, :role, false, now(), now(), 'ru')",
        id=staff_id,
        role=role,
    )
    return staff_id


def _seed_complete_app_user(database_url: str) -> UUID:
    """A registered role-`user` row at revision 0012 with a complete profile."""
    user_id = uuid4()
    _query(
        database_url,
        "INSERT INTO users (id, email, role, status, authorization_version, is_verified, "
        "created_at, updated_at, effective_language, display_name, date_of_birth, city_id, "
        "gender, interest_ids, spoken_languages) VALUES (:id, NULL, 'user', 'active', 2, false, "
        "now(), now(), 'ru', 'Aliya', :birth, :city, 'female', ARRAY[:interest]::uuid[], "
        "ARRAY['ru']::varchar[])",
        id=user_id,
        birth=date(1995, 5, 17),
        city=SEED_CITY_ID,
        interest=uuid4(),
    )
    return user_id


def _seed_auth_rows(database_url: str, user_id: UUID) -> None:
    """A live session and a phone identity of the account (revision 0012)."""
    _query(
        database_url,
        "INSERT INTO auth_sessions (id, user_id, kind, platform, scope, refresh_token_hash, "
        "last_active_at, expires_at) VALUES (:id, :user, 'app', 'ios', 'full', :hash, now(), "
        "now() + interval '1 day')",
        id=uuid4(),
        user=user_id,
        hash=uuid4().hex + uuid4().hex,
    )
    _query(
        database_url,
        "INSERT INTO auth_identities (id, user_id, provider, subject, verified_at) "
        "VALUES (:id, :user, 'phone', :subject, now())",
        id=uuid4(),
        user=user_id,
        subject=uuid4().hex,
    )


_ACCOUNT_COLUMNS = (
    "SELECT status, display_name, date_of_birth, city_id, gender, interest_ids, "
    "spoken_languages, authorization_version, deleted_at FROM users WHERE id = :id"
)


def test_the_retirement_tombstones_template_rows_and_leaves_the_rest(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, BEFORE_USERS_SCHEMA)
    template = _seed_template_user(empty_database_url, status="active", full_name="Template")
    banned = _seed_template_user(empty_database_url, status="blocked")
    pending = _seed_template_user(
        empty_database_url, status="deletion_requested", full_name="Pending"
    )
    erased = _seed_template_user(empty_database_url, status="deleted")
    command.upgrade(config, BEFORE_RETIREMENT)
    registered = _seed_complete_app_user(empty_database_url)
    staff = _seed_template_staff(empty_database_url, role="admin")
    tombstoned = (template, banned, pending)
    for user_id in (*tombstoned, registered):
        _seed_auth_rows(empty_database_url, user_id)
    before = {
        user_id: _query(empty_database_url, _ACCOUNT_COLUMNS, id=user_id)
        for user_id in (registered, staff, erased)
    }
    versions = {
        user_id: _query(
            empty_database_url,
            "SELECT authorization_version FROM users WHERE id = :id",
            id=user_id,
        )[0][0]
        for user_id in tombstoned
    }
    assert _query(
        empty_database_url,
        "SELECT count(*) FROM user_deletions WHERE user_id = :id AND status <> 'completed'",
        id=pending,
    ) == [(1,)]

    command.upgrade(config, RETIREMENT)

    for user_id in (registered, staff, erased):
        assert _query(empty_database_url, _ACCOUNT_COLUMNS, id=user_id) == before[user_id]
    for user_id in tombstoned:
        row = _query(
            empty_database_url,
            "SELECT status, status_until, status_reason_code, status_case_id, display_name, "
            "date_of_birth, gender, city_id, interest_ids, spoken_languages, "
            "authorization_version, deleted_at IS NOT NULL, deletion_requested_at, "
            "deletion_due_on FROM users WHERE id = :id",
            id=user_id,
        )[0]
        assert row == (
            "deleted",
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            [],
            [],
            versions[user_id] + 1,
            True,
            None,
            None,
        )
        assert _query(
            empty_database_url,
            "SELECT count(*) FROM auth_sessions WHERE user_id = :id AND revoked_at IS NULL",
            id=user_id,
        ) == [(0,)]
        assert _query(
            empty_database_url,
            "SELECT count(*) FROM auth_sessions WHERE user_id = :id AND revoke_reason = "
            "'account_status'",
            id=user_id,
        ) == [(1,)]
        assert _query(
            empty_database_url,
            "SELECT count(*) FROM auth_identities WHERE user_id = :id",
            id=user_id,
        ) == [(0,)]
        assert _query(
            empty_database_url,
            "SELECT count(*) FROM user_deletions WHERE user_id = :id AND status <> 'completed'",
            id=user_id,
        ) == [(0,)]
    assert _query(
        empty_database_url,
        "SELECT status, completed_at IS NOT NULL FROM user_deletions WHERE user_id = :id",
        id=pending,
    ) == [("completed", True)]
    assert _query(
        empty_database_url,
        "SELECT count(*) FROM auth_sessions WHERE user_id = :id AND revoked_at IS NULL",
        id=registered,
    ) == [(1,)]
    assert _query(
        empty_database_url,
        "SELECT count(*) FROM auth_identities WHERE user_id = :id",
        id=registered,
    ) == [(1,)]
    assert _query(
        empty_database_url,
        "SELECT convalidated FROM pg_constraint WHERE conname = 'ck_users_app_profile'",
    ) == [(True,)]


def test_the_retirement_drops_the_template_columns_and_tables(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, BEFORE_RETIREMENT)

    command.upgrade(config, "head")

    tables = {row[0] for row in _query(empty_database_url, "SELECT tablename FROM pg_tables")}
    columns = {
        row[0]
        for row in _query(
            empty_database_url,
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'users'",
        )
    }
    assert {"user_profiles", "user_preferences"}.isdisjoint(tables)
    assert {"email", "is_verified"}.isdisjoint(columns)
    assert {"display_name", "deleted_at", "authorization_version"} <= columns
    _autocommit(empty_database_url, "CREATE EXTENSION postgis_topology")
    command.upgrade(config, "head")
    command.check(config)


def test_the_retirement_cannot_be_downgraded(empty_database_url: str) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, RETIREMENT)

    with pytest.raises(RuntimeError, match="cannot be downgraded"):
        command.downgrade(config, BEFORE_RETIREMENT)


def test_the_app_profile_check_applies_to_updates_of_migrated_rows(
    empty_database_url: str,
) -> None:
    config = alembic_config(empty_database_url)
    command.upgrade(config, BEFORE_USERS_SCHEMA)
    template_user = _seed_template_user(empty_database_url, status="active")
    command.upgrade(config, BEFORE_RETIREMENT)

    with pytest.raises(IntegrityError, match="ck_users_app_profile"):
        _query(
            empty_database_url,
            "UPDATE users SET status = 'banned' WHERE id = :id",
            id=template_user,
        )
    _query(
        empty_database_url,
        "UPDATE users SET date_of_birth = :birth, city_id = :city, display_name = 'Aliya' "
        "WHERE id = :id",
        id=template_user,
        birth=date(1995, 5, 17),
        city=SEED_CITY_ID,
    )
    _query(
        empty_database_url,
        "UPDATE users SET status = 'banned' WHERE id = :id",
        id=template_user,
    )

    assert _query(
        empty_database_url, "SELECT status FROM users WHERE id = :id", id=template_user
    ) == [("banned",)]
