import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.auth.infrastructure.persistence.sqlalchemy_models import (
    AuthIdentityModel,
    AuthSessionModel,
    AuthStaffCredentialModel,
)

pytestmark = pytest.mark.integration

_COLUMNS = """
    SELECT column_name, data_type, character_maximum_length, is_nullable, column_default
    FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = :table
"""
_CONSTRAINTS = """
    SELECT constraint_row.conname, constraint_row.contype::text,
        pg_get_constraintdef(constraint_row.oid)
    FROM pg_constraint AS constraint_row
    JOIN pg_class AS relation ON relation.oid = constraint_row.conrelid
    JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
    WHERE namespace.nspname = 'public' AND relation.relname = :table
      AND constraint_row.contype IN ('p', 'u', 'c', 'f', 'x')
"""
_INDEXES = """
    SELECT indexname, indexdef FROM pg_indexes
    WHERE schemaname = 'public' AND tablename = :table
"""

# auth.md §2.1: column -> (type, length, nullable)
IDENTITY_COLUMNS = {
    "id": ("uuid", None, "NO"),
    "user_id": ("uuid", None, "NO"),
    "provider": ("character varying", 8, "NO"),
    "subject": ("character varying", 255, "NO"),
    "email": ("character varying", 320, "YES"),
    "verified_at": ("timestamp with time zone", None, "NO"),
    "created_at": ("timestamp with time zone", None, "NO"),
}
# auth.md §2.2
SESSION_COLUMNS = {
    "id": ("uuid", None, "NO"),
    "user_id": ("uuid", None, "NO"),
    "kind": ("character varying", 5, "NO"),
    "platform": ("character varying", 8, "NO"),
    "scope": ("character varying", 20, "NO"),
    "device_label": ("character varying", 128, "YES"),
    "app_version": ("character varying", 32, "YES"),
    "refresh_token_hash": ("character", 64, "NO"),
    "previous_refresh_token_hash": ("character", 64, "YES"),
    "created_at": ("timestamp with time zone", None, "NO"),
    "last_active_at": ("timestamp with time zone", None, "NO"),
    "expires_at": ("timestamp with time zone", None, "NO"),
    "revoked_at": ("timestamp with time zone", None, "YES"),
    "revoke_reason": ("character varying", 20, "YES"),
    "revoked_by_session_id": ("uuid", None, "YES"),
}


async def _release_connections(session_maker: async_sessionmaker[AsyncSession]) -> None:
    # Each helper runs its own event loop; pooled connections must not outlive it.
    await session_maker.kw["bind"].dispose()


def _rows(session_maker: async_sessionmaker[AsyncSession], statement: str, table: str) -> list[Any]:
    async def scenario() -> list[Any]:
        try:
            async with session_maker() as session:
                return list(await session.execute(text(statement), {"table": table}))
        finally:
            await _release_connections(session_maker)

    return asyncio.run(scenario())


def _columns(session_maker: async_sessionmaker[AsyncSession], table: str) -> dict[str, Any]:
    return {row[0]: row for row in _rows(session_maker, _COLUMNS, table)}


def _constraints(
    session_maker: async_sessionmaker[AsyncSession], table: str
) -> dict[str, tuple[str, str]]:
    return {row[0]: (row[1], row[2]) for row in _rows(session_maker, _CONSTRAINTS, table)}


def _indexes(session_maker: async_sessionmaker[AsyncSession], table: str) -> dict[str, str]:
    return {row[0]: row[1] for row in _rows(session_maker, _INDEXES, table)}


def _assert_columns(columns: Mapping[str, Any], expected: Mapping[str, tuple[Any, ...]]) -> None:
    assert set(columns) == set(expected)
    for name, (data_type, length, nullable) in expected.items():
        assert columns[name][1:4] == (data_type, length, nullable), name


def test_auth_identities_matches_the_contract(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    columns = _columns(integration_session_maker, "auth_identities")
    constraints = _constraints(integration_session_maker, "auth_identities")
    indexes = _indexes(integration_session_maker, "auth_identities")

    _assert_columns(columns, IDENTITY_COLUMNS)
    assert columns["created_at"][4] == "now()"
    assert {name: kind for name, (kind, _) in constraints.items()} == {
        "pk_auth_identities": "p",
        "uq_auth_identities_provider_subject": "u",
        "uq_auth_identities_user_provider": "u",
        "ck_auth_identities_provider": "c",
    }
    assert constraints["uq_auth_identities_provider_subject"][1] == "UNIQUE (provider, subject)"
    assert constraints["uq_auth_identities_user_provider"][1] == "UNIQUE (user_id, provider)"
    assert indexes["ix_auth_identities_user"].endswith("USING btree (user_id)")


def test_auth_sessions_matches_the_contract(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    columns = _columns(integration_session_maker, "auth_sessions")
    constraints = _constraints(integration_session_maker, "auth_sessions")
    indexes = _indexes(integration_session_maker, "auth_sessions")

    _assert_columns(columns, SESSION_COLUMNS)
    assert columns["created_at"][4] == "now()"
    assert {name: kind for name, (kind, _) in constraints.items()} == {
        "pk_auth_sessions": "p",
        "uq_auth_sessions_refresh_hash": "u",
        "ck_auth_sessions_kind": "c",
        "ck_auth_sessions_platform": "c",
        "ck_auth_sessions_scope": "c",
        "ck_auth_sessions_revoke_reason": "c",
    }
    assert constraints["uq_auth_sessions_refresh_hash"][1] == "UNIQUE (refresh_token_hash)"
    assert indexes["ix_auth_sessions_user_active"].endswith(
        "USING btree (user_id) WHERE (revoked_at IS NULL)"
    )
    assert indexes["ix_auth_sessions_expires"].endswith("USING btree (expires_at)")
    assert indexes["ix_auth_sessions_revoked"].endswith(
        "USING btree (revoked_at) WHERE (revoked_at IS NOT NULL)"
    )
    assert indexes["ix_auth_sessions_previous_refresh_hash"].endswith(
        "USING btree (previous_refresh_token_hash) WHERE (previous_refresh_token_hash IS NOT NULL)"
    )


# auth.md §2.4
ACTIVITY_DAY_COLUMNS = {
    "day": ("date", None, "NO"),
    "user_id": ("uuid", None, "NO"),
    "is_kz": ("boolean", None, "NO"),
}


def test_auth_user_activity_days_matches_the_contract(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    columns = _columns(integration_session_maker, "auth_user_activity_days")
    constraints = _constraints(integration_session_maker, "auth_user_activity_days")

    _assert_columns(columns, ACTIVITY_DAY_COLUMNS)
    assert constraints == {"pk_auth_user_activity_days": ("p", "PRIMARY KEY (day, user_id)")}


def _identity(user_id: UUID, provider: str, subject: str) -> AuthIdentityModel:
    return AuthIdentityModel(
        id=uuid4(),
        user_id=user_id,
        provider=provider,
        subject=subject,
        verified_at=datetime.now(UTC),
    )


def _violated_constraint(
    session_maker: async_sessionmaker[AsyncSession], *rows: object
) -> str | None:
    async def scenario() -> str | None:
        try:
            async with session_maker() as session:
                session.add_all(rows)
                try:
                    await session.commit()
                except IntegrityError as error:
                    driver_error = error.orig.__cause__ if error.orig is not None else None
                    return getattr(driver_error, "constraint_name", None) or str(error)
                return None
        finally:
            await _release_connections(session_maker)

    return asyncio.run(scenario())


def test_one_account_per_provider_identity(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    violated = _violated_constraint(
        integration_session_maker,
        _identity(uuid4(), "phone", "+77011234567"),
    )
    assert violated is None

    violated = _violated_constraint(
        integration_session_maker,
        _identity(uuid4(), "phone", "+77011234567"),
    )

    assert violated == "uq_auth_identities_provider_subject"


def test_one_identity_per_provider_and_account(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    user_id = uuid4()
    assert (
        _violated_constraint(integration_session_maker, _identity(user_id, "phone", "+77011234567"))
        is None
    )

    violated = _violated_constraint(
        integration_session_maker,
        _identity(user_id, "phone", "+77017654321"),
    )

    assert violated == "uq_auth_identities_user_provider"


def test_identity_provider_outside_the_enum_is_refused(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    violated = _violated_constraint(
        integration_session_maker,
        _identity(uuid4(), "email", "someone@example.com"),
    )

    assert violated == "ck_auth_identities_provider"


def _session_row(refresh_token_hash: str, **overrides: Any) -> AuthSessionModel:
    now = datetime.now(UTC)
    values: dict[str, Any] = {
        "id": uuid4(),
        "user_id": uuid4(),
        "kind": "app",
        "platform": "ios",
        "scope": "full",
        "refresh_token_hash": refresh_token_hash,
        "last_active_at": now,
        "expires_at": now + timedelta(days=30),
    }
    values.update(overrides)
    return AuthSessionModel(**values)


def test_refresh_token_hash_is_unique(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    assert _violated_constraint(integration_session_maker, _session_row("a" * 64)) is None

    violated = _violated_constraint(integration_session_maker, _session_row("a" * 64))

    assert violated == "uq_auth_sessions_refresh_hash"


@pytest.mark.parametrize(
    ("column", "value", "constraint"),
    [
        ("kind", "robot", "ck_auth_sessions_kind"),
        ("platform", "tv", "ck_auth_sessions_platform"),
        ("scope", "partial", "ck_auth_sessions_scope"),
        ("revoke_reason", "bored", "ck_auth_sessions_revoke_reason"),
    ],
)
def test_session_enum_outside_the_contract_is_refused(
    integration_session_maker: async_sessionmaker[AsyncSession],
    column: str,
    value: str,
    constraint: str,
) -> None:
    violated = _violated_constraint(
        integration_session_maker, _session_row("b" * 64, **{column: value})
    )

    assert violated == constraint


def test_session_accepts_every_contract_revoke_reason(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    reasons = [
        "sign_out",
        "revoked_by_user",
        "expired",
        "account_status",
        "account_linked",
        "token_reuse",
        "idle_timeout",
    ]
    rows = [
        _session_row(f"{index:064d}", revoke_reason=reason, revoked_at=datetime.now(UTC))
        for index, reason in enumerate(reasons)
    ]

    assert _violated_constraint(integration_session_maker, *rows) is None


# auth.md §2.3
STAFF_CREDENTIAL_COLUMNS = {
    "user_id": ("uuid", None, "NO"),
    "email": ("character varying", 320, "NO"),
    "password_hash": ("character varying", 255, "YES"),
    "password_set_at": ("timestamp with time zone", None, "YES"),
    "setup_token_hash": ("character", 64, "YES"),
    "setup_token_expires_at": ("timestamp with time zone", None, "YES"),
    "failed_attempts": ("smallint", None, "NO"),
    "locked_until": ("timestamp with time zone", None, "YES"),
    "is_emergency": ("boolean", None, "NO"),
    "disabled_at": ("timestamp with time zone", None, "YES"),
    "last_sign_in_at": ("timestamp with time zone", None, "YES"),
    "created_at": ("timestamp with time zone", None, "NO"),
}


def _staff_row(email: str, **overrides: Any) -> AuthStaffCredentialModel:
    return AuthStaffCredentialModel(user_id=uuid4(), email=email, **overrides)


def test_auth_staff_credentials_matches_the_contract(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    columns = _columns(integration_session_maker, "auth_staff_credentials")
    constraints = _constraints(integration_session_maker, "auth_staff_credentials")
    indexes = _indexes(integration_session_maker, "auth_staff_credentials")

    _assert_columns(columns, STAFF_CREDENTIAL_COLUMNS)
    assert columns["created_at"][4] == "now()"
    assert columns["failed_attempts"][4] == "0"
    assert columns["is_emergency"][4] == "false"
    assert {name: kind for name, (kind, _) in constraints.items()} == {
        "pk_auth_staff_credentials": "p",
        "uq_auth_staff_credentials_email": "u",
        "ck_auth_staff_credentials_email_lower": "c",
    }
    assert constraints["pk_auth_staff_credentials"][1] == "PRIMARY KEY (user_id)"
    assert constraints["uq_auth_staff_credentials_email"][1] == "UNIQUE (email)"
    assert indexes["ix_auth_staff_credentials_setup_token"].endswith(
        "USING btree (setup_token_hash) WHERE (setup_token_hash IS NOT NULL)"
    )


def test_staff_credentials_reference_no_other_table(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    constraints = _constraints(integration_session_maker, "auth_staff_credentials")

    assert [name for name, (kind, _) in constraints.items() if kind == "f"] == []


def test_staff_credentials_take_the_contract_defaults(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    row = _staff_row("defaults@example.com")
    assert _violated_constraint(integration_session_maker, row) is None

    async def scenario() -> tuple[int, bool, Any]:
        try:
            async with integration_session_maker() as session:
                stored = await session.get(AuthStaffCredentialModel, row.user_id)
                assert stored is not None
                return stored.failed_attempts, stored.is_emergency, stored.password_hash
        finally:
            await _release_connections(integration_session_maker)

    assert asyncio.run(scenario()) == (0, False, None)


def test_staff_email_is_unique(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    assert _violated_constraint(integration_session_maker, _staff_row("same@example.com")) is None

    violated = _violated_constraint(integration_session_maker, _staff_row("same@example.com"))

    assert violated == "uq_auth_staff_credentials_email"


def test_staff_email_must_be_lower_cased(
    integration_session_maker: async_sessionmaker[AsyncSession],
) -> None:
    violated = _violated_constraint(integration_session_maker, _staff_row("Mixed@Example.com"))

    assert violated == "ck_auth_staff_credentials_email_lower"
