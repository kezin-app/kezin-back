"""The audits schema over PostgreSQL: columns, checks, indexes and the immutability triggers
(`audits.md` §2; BRQ-13 R6, R7, AC6; Q-AUDITS-2; D-28)."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.audits.infrastructure.persistence.sqlalchemy_models import (
    AuditAccessEntryModel,
    AuditActionEntryModel,
)

pytestmark = pytest.mark.integration

NOW = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)
HASH = "a" * 64
SessionMaker = async_sessionmaker[AsyncSession]


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


def _action_entry(**columns: Any) -> AuditActionEntryModel:
    values: dict[str, Any] = {
        "id": uuid4(),
        "occurred_at": NOW,
        "actor_kind": "staff",
        "actor_id": uuid4(),
        "actor_role": "moderator",
        "action": "users.user.suspend",
        "module": "users",
        "object_type": "user",
        "object_id": uuid4(),
        "entry_hash": HASH,
    }
    values.update(columns)
    return AuditActionEntryModel(**values)


def _access_entry(**columns: Any) -> AuditAccessEntryModel:
    values: dict[str, Any] = {
        "id": uuid4(),
        "occurred_at": NOW,
        "actor_id": uuid4(),
        "actor_role": "admin",
        "access_kind": "profile_view",
        "object_type": "user",
        "object_id": uuid4(),
        "purge_after": date(2027, 11, 29),
    }
    values.update(columns)
    return AuditAccessEntryModel(**values)


async def _insert(session_maker: SessionMaker, entry: Any) -> UUID:
    async with session_maker() as session:
        session.add(entry)
        await session.commit()
    return entry.id


async def _scalar(session_maker: SessionMaker, statement: str, **parameters: Any) -> Any:
    async with session_maker() as session:
        return (await session.execute(text(statement), parameters)).scalar_one()


async def _refused(
    session_maker: SessionMaker,
    statement: str,
    *,
    setting: str | None = None,
    **parameters: Any,
) -> str:
    async with session_maker() as session:
        if setting is not None:
            await session.execute(text(f"SET LOCAL kezin.audit_purge = '{setting}'"))
        with pytest.raises(DBAPIError) as raised:
            await session.execute(text(statement), parameters)
        await session.rollback()
    return str(raised.value)


@_async_test
async def test_tables_columns_and_indexes_follow_the_contract(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        columns = {
            (row.table_name, row.column_name): row
            for row in (
                await session.execute(
                    text(
                        "SELECT table_name, column_name, is_nullable, data_type, "
                        "character_maximum_length, is_identity, identity_generation "
                        "FROM information_schema.columns "
                        "WHERE table_name IN ('audit_action_entries', 'audit_access_entries')"
                    )
                )
            )
        }
        indexes = {
            row[0]
            for row in await session.execute(
                text(
                    "SELECT indexname FROM pg_indexes "
                    "WHERE tablename IN ('audit_action_entries', 'audit_access_entries')"
                )
            )
        }

    assert len([key for key in columns if key[0] == "audit_action_entries"]) == 21
    assert len([key for key in columns if key[0] == "audit_access_entries"]) == 12
    seq = columns[("audit_action_entries", "seq")]
    assert (seq.data_type, seq.is_identity, seq.identity_generation) == (
        "bigint",
        "YES",
        "ALWAYS",
    )
    assert columns[("audit_action_entries", "actor_id")].is_nullable == "YES"
    assert columns[("audit_access_entries", "actor_id")].is_nullable == "NO"
    assert columns[("audit_action_entries", "prev_hash")].is_nullable == "YES"
    assert columns[("audit_action_entries", "entry_hash")].character_maximum_length == 64
    assert columns[("audit_action_entries", "rule_code")].character_maximum_length == 3
    assert columns[("audit_access_entries", "reason")].character_maximum_length == 1000
    assert {
        "pk_audit_action_entries",
        "uq_audit_action_entries_seq",
        "ix_audit_action_entries_occurred_at",
        "ix_audit_action_entries_actor",
        "ix_audit_action_entries_object",
        "ix_audit_action_entries_case",
        "ix_audit_action_entries_emergency",
        "pk_audit_access_entries",
        "ix_audit_access_entries_actor",
        "ix_audit_access_entries_object",
        "ix_audit_access_entries_purge_after",
    } == indexes


@_async_test
async def test_the_audit_tables_have_no_foreign_keys(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        keys = (
            await session.execute(
                text(
                    "SELECT conname FROM pg_constraint WHERE contype = 'f' AND "
                    "(conrelid::regclass::text LIKE 'audit_%' "
                    "OR confrelid::regclass::text LIKE 'audit_%')"
                )
            )
        ).all()

    assert keys == []


@_async_test
async def test_an_action_entry_is_stored_with_defaults_and_a_rising_gap_tolerant_seq(
    integration_session_maker: SessionMaker,
) -> None:
    first = await _insert(integration_session_maker, _action_entry())
    async with integration_session_maker() as session:
        session.add(_action_entry())
        await session.flush()
        await session.rollback()
    second = await _insert(integration_session_maker, _action_entry())

    async with integration_session_maker() as session:
        rows = {
            row.id: row
            for row in (
                await session.execute(
                    text(
                        "SELECT id, seq, is_emergency, details, prev_hash FROM audit_action_entries"
                    )
                )
            )
        }
    assert rows[first].is_emergency is False
    assert rows[first].details == {}
    assert rows[first].prev_hash is None
    assert rows[second].seq > rows[first].seq + 1


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_action_entries SET reason = 'edited'",
        "UPDATE audit_action_entries SET entry_hash = repeat('b', 64)",
        "DELETE FROM audit_action_entries",
        "TRUNCATE TABLE audit_action_entries",
    ],
)
@_async_test
async def test_the_database_refuses_to_change_an_action_entry(
    integration_session_maker: SessionMaker, statement: str
) -> None:
    entry_id = await _insert(integration_session_maker, _action_entry(reason="original"))

    message = await _refused(integration_session_maker, statement)

    assert "append-only" in message
    assert (
        await _scalar(
            integration_session_maker,
            "SELECT reason FROM audit_action_entries WHERE id = :id",
            id=entry_id,
        )
        == "original"
    )


@_async_test
async def test_the_purge_setting_does_not_open_the_action_entries(
    integration_session_maker: SessionMaker,
) -> None:
    await _insert(integration_session_maker, _action_entry())

    for statement in ("DELETE FROM audit_action_entries", "TRUNCATE TABLE audit_action_entries"):
        assert "append-only" in await _refused(integration_session_maker, statement, setting="on")

    assert (
        await _scalar(integration_session_maker, "SELECT count(*) FROM audit_action_entries") == 1
    )


@_async_test
async def test_the_database_refuses_to_update_an_access_entry_even_in_the_purge_job(
    integration_session_maker: SessionMaker,
) -> None:
    entry_id = await _insert(integration_session_maker, _access_entry(reason="original"))

    for setting in (None, "on"):
        message = await _refused(
            integration_session_maker,
            "UPDATE audit_access_entries SET reason = 'edited' WHERE id = :id",
            setting=setting,
            id=entry_id,
        )
        assert "append-only" in message

    assert (
        await _scalar(
            integration_session_maker,
            "SELECT reason FROM audit_access_entries WHERE id = :id",
            id=entry_id,
        )
        == "original"
    )


@pytest.mark.parametrize("setting", [None, "off", ""])
@pytest.mark.parametrize(
    "statement",
    ["DELETE FROM audit_access_entries", "TRUNCATE TABLE audit_access_entries"],
)
@_async_test
async def test_the_database_refuses_to_delete_access_entries_outside_the_purge_job(
    integration_session_maker: SessionMaker, statement: str, setting: str | None
) -> None:
    await _insert(integration_session_maker, _access_entry())

    message = await _refused(integration_session_maker, statement, setting=setting)

    assert "outside the purge job" in message
    assert (
        await _scalar(integration_session_maker, "SELECT count(*) FROM audit_access_entries") == 1
    )


@_async_test
async def test_the_purge_setting_allows_deleting_access_entries_in_that_transaction_only(
    integration_session_maker: SessionMaker,
) -> None:
    old = await _insert(integration_session_maker, _access_entry(purge_after=date(2026, 11, 28)))
    kept = await _insert(integration_session_maker, _access_entry(purge_after=date(2026, 11, 30)))

    async with integration_session_maker() as session:
        await session.execute(text("SET LOCAL kezin.audit_purge = 'on'"))
        deleted = await session.execute(
            text("DELETE FROM audit_access_entries WHERE purge_after < :today"),
            {"today": date(2026, 11, 29)},
        )
        await session.commit()
    assert deleted.rowcount == 1

    async with integration_session_maker() as session:
        remaining = {
            row[0] for row in await session.execute(text("SELECT id FROM audit_access_entries"))
        }
    assert remaining == {kept}
    assert old not in remaining
    assert "outside the purge job" in await _refused(
        integration_session_maker, "DELETE FROM audit_access_entries"
    )


@_async_test
async def test_the_purge_setting_allows_truncating_access_entries(
    integration_session_maker: SessionMaker,
) -> None:
    await _insert(integration_session_maker, _access_entry())

    async with integration_session_maker() as session:
        await session.execute(text("SET LOCAL kezin.audit_purge = 'on'"))
        await session.execute(text("TRUNCATE TABLE audit_access_entries"))
        await session.commit()

    assert (
        await _scalar(integration_session_maker, "SELECT count(*) FROM audit_access_entries") == 0
    )


@pytest.mark.parametrize(
    ("columns", "constraint"),
    [
        ({"actor_kind": "robot"}, "ck_audit_action_entries_actor_kind"),
        ({"actor_role": "owner"}, "ck_audit_action_entries_actor_role"),
        ({"action": "users.suspend"}, "ck_audit_action_entries_action"),
        ({"action": "Users.User.Suspend"}, "ck_audit_action_entries_action"),
        ({"action": "users.user.suspend.now"}, "ck_audit_action_entries_action"),
        ({"reason": "x" * 2001}, "ck_audit_action_entries_reason"),
        ({"rule_code": "P100"}, "value too long"),
        ({"entry_hash": "a" * 65}, "value too long"),
    ],
)
@_async_test
async def test_an_action_entry_that_breaks_a_column_rule_is_refused(
    integration_session_maker: SessionMaker, columns: dict[str, Any], constraint: str
) -> None:
    with pytest.raises(DBAPIError, match=constraint):
        await _insert(integration_session_maker, _action_entry(**columns))


@_async_test
async def test_an_action_entry_accepts_a_system_actor_without_id_or_role_and_a_long_reason(
    integration_session_maker: SessionMaker,
) -> None:
    await _insert(
        integration_session_maker,
        _action_entry(
            actor_kind="system",
            actor_id=None,
            actor_role=None,
            object_id=None,
            reason="x" * 2000,
            action="reports.moderation.applied",
        ),
    )

    assert (
        await _scalar(integration_session_maker, "SELECT count(*) FROM audit_action_entries") == 1
    )


@pytest.mark.parametrize(
    ("columns", "constraint"),
    [
        ({"actor_role": "user"}, "ck_audit_access_entries_actor_role"),
        ({"access_kind": "profile_edit"}, "ck_audit_access_entries_access_kind"),
        ({"reason": "x" * 1001}, "value too long"),
    ],
)
@_async_test
async def test_an_access_entry_that_breaks_a_column_rule_is_refused(
    integration_session_maker: SessionMaker, columns: dict[str, Any], constraint: str
) -> None:
    with pytest.raises(DBAPIError, match=constraint):
        await _insert(integration_session_maker, _access_entry(**columns))


@pytest.mark.parametrize(
    "access_kind",
    [
        "profile_view",
        "case_view",
        "event_view",
        "blocks_view",
        "invitation_file_view",
        "phone_search",
        "data_export",
        "deletion",
        "csv_export",
        "access_log_view",
    ],
)
@_async_test
async def test_every_contract_access_kind_is_accepted(
    integration_session_maker: SessionMaker, access_kind: str
) -> None:
    await _insert(
        integration_session_maker,
        _access_entry(access_kind=access_kind, purge_after=NOW.date() + timedelta(days=365)),
    )

    assert (
        await _scalar(integration_session_maker, "SELECT count(*) FROM audit_access_entries") == 1
    )


@_async_test
async def test_index_definitions_keep_the_descending_order_and_the_emergency_predicate(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        definitions = {
            row.indexname: row.indexdef
            for row in await session.execute(
                text("SELECT indexname, indexdef FROM pg_indexes WHERE tablename LIKE 'audit_%'")
            )
        }

    assert "(occurred_at DESC)" in definitions["ix_audit_action_entries_occurred_at"]
    assert "(actor_id, occurred_at DESC)" in definitions["ix_audit_action_entries_actor"]
    assert (
        "(object_type, object_id, occurred_at DESC)"
        in definitions["ix_audit_action_entries_object"]
    )
    assert "WHERE is_emergency" in definitions["ix_audit_action_entries_emergency"]
    assert "(actor_id, occurred_at DESC)" in definitions["ix_audit_access_entries_actor"]
    assert "(purge_after)" in definitions["ix_audit_access_entries_purge_after"]
