"""The incidents schema over PostgreSQL: columns, checks, indexes and the immutability triggers
(`incidents.md` §2; BRQ-13 R6, S5; SPEC CAP-1, DEC-I8; D-27). Every forbidden change is tried
against the real database."""

import asyncio
import functools
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.incidents.infrastructure.persistence.sqlalchemy_models import (
    IncidentCounterModel,
    IncidentModel,
    IncidentStepModel,
    IncidentUserNoticeModel,
)

pytestmark = pytest.mark.integration

DISCOVERED = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
REGISTERED = DISCOVERED + timedelta(minutes=30)
SessionMaker = async_sessionmaker[AsyncSession]
TABLES = ("incidents", "incident_steps", "incident_user_notices", "incident_counter")
TEXTS = {"ru": "Уведомление", "kk": "Хабарлама", "en": "Notice"}


def _async_test(test: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(test)
    def run(*args: Any, **kwargs: Any) -> None:
        asyncio.run(test(*args, **kwargs))

    return run


def _incident(**columns: Any) -> IncidentModel:
    values: dict[str, Any] = {
        "id": uuid4(),
        "incident_number": "INC-2026-001",
        "title": "Leaked export",
        "description": "An export file was reachable without a session.",
        "discovered_at": DISCOVERED,
        "registered_at": REGISTERED,
        "registered_by": uuid4(),
        "responsible_person": "Responsible Person",
        "systems": ["backend"],
        "data_categories": ["phone"],
        "subjects_count_estimate": 12,
        "consequences": "Phone numbers exposed",
        "authority_due_at": DISCOVERED + timedelta(days=1),
    }
    values.update(columns)
    return IncidentModel(**values)


def _step(incident_id: UUID, **columns: Any) -> IncidentStepModel:
    values: dict[str, Any] = {
        "id": uuid4(),
        "incident_id": incident_id,
        "kind": "contain",
        "done_at": REGISTERED,
        "note": "Link revoked",
        "evidence_ref": "ticket-1",
        "recorded_by": uuid4(),
        "recorded_at": REGISTERED,
    }
    values.update(columns)
    return IncidentStepModel(**values)


def _notice(incident_id: UUID, **columns: Any) -> IncidentUserNoticeModel:
    values: dict[str, Any] = {
        "id": uuid4(),
        "incident_id": incident_id,
        "audience": "listed_users",
        "user_ids": [uuid4(), uuid4()],
        "recipients_count": 2,
        "channels": ["in_app", "push"],
        "texts": TEXTS,
        "sent_at": REGISTERED,
        "sent_by": uuid4(),
    }
    values.update(columns)
    return IncidentUserNoticeModel(**values)


async def _insert(session_maker: SessionMaker, *rows: Any) -> None:
    async with session_maker() as session:
        for row in rows:
            session.add(row)
            await session.flush()
        await session.commit()


async def _seed(session_maker: SessionMaker) -> tuple[UUID, UUID, UUID]:
    incident = _incident()
    step = _step(incident.id)
    notice = _notice(incident.id)
    await _insert(
        session_maker, incident, step, notice, IncidentCounterModel(year=2026, last_value=1)
    )
    return incident.id, step.id, notice.id


async def _execute(session_maker: SessionMaker, statement: str, **parameters: Any) -> None:
    async with session_maker() as session:
        await session.execute(text(statement), parameters)
        await session.commit()


async def _scalar(session_maker: SessionMaker, statement: str, **parameters: Any) -> Any:
    async with session_maker() as session:
        return (await session.execute(text(statement), parameters)).scalar_one()


async def _refused(session_maker: SessionMaker, statement: str, **parameters: Any) -> str:
    async with session_maker() as session:
        with pytest.raises(DBAPIError) as raised:
            await session.execute(text(statement), parameters)
        await session.rollback()
    return str(raised.value)


async def _violates(session_maker: SessionMaker, row: Any) -> str:
    async with session_maker() as session:
        session.add(row)
        with pytest.raises(DBAPIError) as raised:
            await session.flush()
        await session.rollback()
    return str(raised.value)


@_async_test
async def test_tables_columns_and_indexes_follow_the_contract(
    integration_session_maker: SessionMaker,
) -> None:
    async with integration_session_maker() as session:
        columns = {
            (row.table_name, row.column_name): row
            for row in await session.execute(
                text(
                    "SELECT table_name, column_name, is_nullable, column_default "
                    "FROM information_schema.columns WHERE table_name = ANY(:tables)"
                ),
                {"tables": list(TABLES)},
            )
        }
        indexes = {
            row[0]
            for row in await session.execute(
                text("SELECT indexname FROM pg_indexes WHERE tablename = ANY(:tables)"),
                {"tables": list(TABLES)},
            )
        }
        foreign_keys = {
            row[0]
            for row in await session.execute(
                text(
                    "SELECT conname FROM pg_constraint "
                    "WHERE contype = 'f' AND conrelid::regclass::text = ANY(:tables)"
                ),
                {"tables": list(TABLES)},
            )
        }
        triggers = {
            row[0]
            for row in await session.execute(
                text(
                    "SELECT tgname FROM pg_trigger "
                    "WHERE NOT tgisinternal AND tgrelid::regclass::text = ANY(:tables)"
                ),
                {"tables": list(TABLES)},
            )
        }

    counts = {table: len([key for key in columns if key[0] == table]) for table in TABLES}
    assert counts == {
        "incidents": 24,
        "incident_steps": 9,
        "incident_user_notices": 9,
        "incident_counter": 2,
    }
    nullable = {key for key, row in columns.items() if row.is_nullable == "YES"}
    assert {column for table, column in nullable if table == "incidents"} == {
        "subjects_count_estimate",
        "consequences",
        "alerted_75_at",
        "overdue_alerted_at",
        "authority_notified_at",
        "users_notified_at",
        "root_cause",
        "fix",
        "not_breach_justification",
        "closed_at",
        "closed_by",
    }
    assert {column for table, column in nullable if table == "incident_steps"} == {
        "note",
        "evidence_ref",
        "classification",
    }
    assert not {column for table, column in nullable if table == "incident_user_notices"}
    assert "'open'" in columns[("incidents", "status")].column_default
    assert "'undetermined'" in columns[("incidents", "classification")].column_default
    assert {
        "pk_incidents",
        "uq_incidents_incident_number",
        "ix_incidents_status_authority_due",
        "pk_incident_steps",
        "ix_incident_steps_incident_recorded",
        "pk_incident_user_notices",
        "ix_incident_user_notices_incident",
        "pk_incident_counter",
    } <= indexes
    assert foreign_keys == {
        "fk_incident_steps_incident_id_incidents",
        "fk_incident_user_notices_incident_id_incidents",
    }
    assert {
        "trg_incidents_guard_update",
        "trg_incident_steps_no_update",
        "trg_incident_user_notices_guard_update",
        "trg_incident_counter_guard_update",
        *(f"trg_{table}_no_delete" for table in TABLES),
        *(f"trg_{table}_no_truncate" for table in TABLES),
    } == triggers


@_async_test
async def test_a_registered_incident_takes_the_defaults(
    integration_session_maker: SessionMaker,
) -> None:
    incident_id, _, _ = await _seed(integration_session_maker)

    async with integration_session_maker() as session:
        row = (
            await session.execute(
                text("SELECT status, classification FROM incidents WHERE id = :id"),
                {"id": incident_id},
            )
        ).one()

    assert tuple(row) == ("open", "undetermined")


@pytest.mark.parametrize(
    ("row_factory", "constraint"),
    [
        (lambda: _incident(incident_number="INC-26-1"), "ck_incidents_incident_number_format"),
        (lambda: _incident(description="too short"), "ck_incidents_description_length"),
        (lambda: _incident(description="x" * 4001), "ck_incidents_description_length"),
        (lambda: _incident(systems=[]), "ck_incidents_systems_not_empty"),
        (lambda: _incident(subjects_count_estimate=-1), "ck_incidents_subjects_count_estimate"),
        (
            lambda: _incident(discovered_at=REGISTERED + timedelta(seconds=1)),
            "ck_incidents_discovered_before_registered",
        ),
        (
            lambda: _incident(authority_due_at=DISCOVERED),
            "ck_incidents_authority_due_after_discovery",
        ),
        (lambda: _incident(status="reopened"), "ck_incidents_status"),
        (lambda: _incident(classification="maybe"), "ck_incidents_classification"),
        (lambda: _incident(status="closed"), "ck_incidents_closed_has_closer"),
        (
            lambda: IncidentCounterModel(year=2026, last_value=1000),
            "ck_incident_counter_last_value",
        ),
    ],
)
@_async_test
async def test_checks_refuse_invalid_incident_rows(
    integration_session_maker: SessionMaker,
    row_factory: Callable[[], Any],
    constraint: str,
) -> None:
    assert constraint in await _violates(integration_session_maker, row_factory())


@pytest.mark.parametrize(
    ("columns", "constraint"),
    [
        ({"kind": "undo"}, "ck_incident_steps_kind"),
        ({"kind": "assess", "classification": None}, "ck_incident_steps_assess_has_classification"),
        ({"kind": "assess", "classification": "maybe"}, "ck_incident_steps_classification"),
        ({"note": "x" * 4001}, "ck_incident_steps_note_length"),
        ({"done_at": REGISTERED + timedelta(seconds=1)}, "ck_incident_steps_done_before_recorded"),
    ],
)
@_async_test
async def test_checks_refuse_invalid_steps(
    integration_session_maker: SessionMaker,
    columns: dict[str, Any],
    constraint: str,
) -> None:
    incident = _incident()
    await _insert(integration_session_maker, incident)

    assert constraint in await _violates(integration_session_maker, _step(incident.id, **columns))


@pytest.mark.parametrize(
    ("columns", "constraint"),
    [
        ({"audience": "everyone"}, "ck_incident_user_notices_audience"),
        ({"channels": []}, "ck_incident_user_notices_channels_not_empty"),
        ({"channels": ["email"]}, "ck_incident_user_notices_channels_known"),
        ({"recipients_count": -1}, "ck_incident_user_notices_recipients_count"),
        ({"texts": {"ru": "a", "kk": "b"}}, "ck_incident_user_notices_texts_locales"),
        ({"texts": ["ru", "kk", "en"]}, "ck_incident_user_notices_texts_locales"),
    ],
)
@_async_test
async def test_checks_refuse_invalid_notices(
    integration_session_maker: SessionMaker,
    columns: dict[str, Any],
    constraint: str,
) -> None:
    incident = _incident()
    await _insert(integration_session_maker, incident)

    assert constraint in await _violates(integration_session_maker, _notice(incident.id, **columns))


@_async_test
async def test_a_step_needs_an_existing_incident(
    integration_session_maker: SessionMaker,
) -> None:
    message = await _violates(integration_session_maker, _step(uuid4()))

    assert "fk_incident_steps_incident_id_incidents" in message


@pytest.mark.parametrize(
    ("column", "expression"),
    [
        ("id", "gen_random_uuid()"),
        ("incident_number", "'INC-2026-002'"),
        ("title", "'Another title'"),
        ("description", "'Another description of the incident'"),
        ("discovered_at", "discovered_at - interval '1 hour'"),
        ("registered_at", "registered_at + interval '1 hour'"),
        ("registered_by", "gen_random_uuid()"),
        ("responsible_person", "'Somebody Else'"),
        ("systems", "ARRAY['backend', 'admin']::varchar[]"),
        ("data_categories", "ARRAY[]::varchar[]"),
        ("subjects_count_estimate", "NULL"),
        ("consequences", "NULL"),
        ("authority_due_at", "authority_due_at + interval '1 day'"),
    ],
)
@_async_test
async def test_business_columns_of_an_incident_never_change(
    integration_session_maker: SessionMaker, column: str, expression: str
) -> None:
    incident_id, _, _ = await _seed(integration_session_maker)

    message = await _refused(
        integration_session_maker,
        f"UPDATE incidents SET {column} = {expression} WHERE id = :id",
        id=incident_id,
    )

    assert f"UPDATE of incidents.{column} is refused" in message


@_async_test
async def test_a_business_column_set_to_its_own_value_is_not_a_change(
    integration_session_maker: SessionMaker,
) -> None:
    incident_id, _, _ = await _seed(integration_session_maker)

    await _execute(
        integration_session_maker,
        "UPDATE incidents SET title = title, status = 'contained' WHERE id = :id",
        id=incident_id,
    )

    assert (
        await _scalar(
            integration_session_maker, "SELECT status FROM incidents WHERE id = :id", id=incident_id
        )
        == "contained"
    )


@_async_test
async def test_the_status_moves_forward_and_never_back(
    integration_session_maker: SessionMaker,
) -> None:
    incident_id, _, _ = await _seed(integration_session_maker)
    forward = ("contained", "authority_notified", "users_notified", "remediated")

    for status in forward:
        await _execute(
            integration_session_maker,
            "UPDATE incidents SET status = :status WHERE id = :id",
            status=status,
            id=incident_id,
        )
    await _execute(
        integration_session_maker,
        "UPDATE incidents SET status = 'remediated' WHERE id = :id",
        id=incident_id,
    )
    for status in ("open", *forward[:-1]):
        message = await _refused(
            integration_session_maker,
            "UPDATE incidents SET status = :status WHERE id = :id",
            status=status,
            id=incident_id,
        )
        assert "UPDATE of incidents.status is refused" in message


@_async_test
async def test_a_closed_incident_refuses_every_update(
    integration_session_maker: SessionMaker,
) -> None:
    incident_id, _, _ = await _seed(integration_session_maker)
    await _execute(
        integration_session_maker,
        "UPDATE incidents SET status = 'closed', classification = 'not_personal_data_breach', "
        "not_breach_justification = 'No personal data', closed_at = now(), "
        "closed_by = gen_random_uuid() WHERE id = :id",
        id=incident_id,
    )

    for assignment in (
        "status = 'closed'",
        "alerted_75_at = now()",
        "users_notified_at = now()",
        "classification = 'personal_data_breach'",
    ):
        message = await _refused(
            integration_session_maker,
            f"UPDATE incidents SET {assignment} WHERE id = :id",
            id=incident_id,
        )
        assert "the incident is closed" in message


@_async_test
async def test_the_classification_changes_but_never_returns_to_undetermined(
    integration_session_maker: SessionMaker,
) -> None:
    incident_id, _, _ = await _seed(integration_session_maker)

    for classification in ("not_personal_data_breach", "personal_data_breach"):
        await _execute(
            integration_session_maker,
            "UPDATE incidents SET classification = :classification WHERE id = :id",
            classification=classification,
            id=incident_id,
        )
    message = await _refused(
        integration_session_maker,
        "UPDATE incidents SET classification = 'undetermined' WHERE id = :id",
        id=incident_id,
    )

    assert "UPDATE of incidents.classification is refused" in message


@pytest.mark.parametrize(
    ("column", "first", "second"),
    [
        ("alerted_75_at", "now()", "now() + interval '1 hour'"),
        ("overdue_alerted_at", "now()", "now() + interval '1 hour'"),
        ("authority_notified_at", "now()", "now() + interval '1 hour'"),
        ("users_notified_at", "now()", "now() + interval '1 hour'"),
        ("root_cause", "'Open bucket'", "'Another cause'"),
        ("fix", "'Bucket closed'", "'Another fix'"),
        ("not_breach_justification", "'No personal data'", "'Another reason'"),
        ("closed_at", "now()", "now() + interval '1 hour'"),
        ("closed_by", "gen_random_uuid()", "gen_random_uuid()"),
    ],
)
@_async_test
async def test_lifecycle_columns_are_set_once(
    integration_session_maker: SessionMaker, column: str, first: str, second: str
) -> None:
    incident_id, _, _ = await _seed(integration_session_maker)
    await _execute(
        integration_session_maker,
        f"UPDATE incidents SET {column} = {first} WHERE id = :id",
        id=incident_id,
    )

    for expression in (second, "NULL"):
        message = await _refused(
            integration_session_maker,
            f"UPDATE incidents SET {column} = {expression} WHERE id = :id",
            id=incident_id,
        )
        assert f"UPDATE of incidents.{column} is refused: the column is set once" in message


@pytest.mark.parametrize("table", TABLES)
@_async_test
async def test_no_row_is_ever_deleted(integration_session_maker: SessionMaker, table: str) -> None:
    await _seed(integration_session_maker)

    message = await _refused(integration_session_maker, f"DELETE FROM {table}")

    assert f"DELETE on {table} is refused" in message
    assert await _scalar(integration_session_maker, f"SELECT count(*) FROM {table}") == 1


@pytest.mark.parametrize("table", TABLES)
@_async_test
async def test_no_table_is_truncated(integration_session_maker: SessionMaker, table: str) -> None:
    await _seed(integration_session_maker)

    message = await _refused(integration_session_maker, f"TRUNCATE TABLE {table} CASCADE")

    assert "TRUNCATE on" in message
    assert await _scalar(integration_session_maker, f"SELECT count(*) FROM {table}") == 1


@pytest.mark.parametrize(
    "assignment",
    [
        "note = 'Corrected'",
        "kind = 'remediate'",
        "done_at = done_at - interval '1 minute'",
        "evidence_ref = NULL",
        "classification = 'personal_data_breach'",
        "recorded_by = gen_random_uuid()",
        "note = note",
    ],
)
@_async_test
async def test_steps_are_never_updated(
    integration_session_maker: SessionMaker, assignment: str
) -> None:
    _, step_id, _ = await _seed(integration_session_maker)

    message = await _refused(
        integration_session_maker,
        f"UPDATE incident_steps SET {assignment} WHERE id = :id",
        id=step_id,
    )

    assert "UPDATE on incident_steps is refused" in message


@_async_test
async def test_notice_recipients_can_be_erased_and_the_count_stays(
    integration_session_maker: SessionMaker,
) -> None:
    _, _, notice_id = await _seed(integration_session_maker)

    await _execute(
        integration_session_maker,
        "UPDATE incident_user_notices SET user_ids = '{}' WHERE id = :id",
        id=notice_id,
    )

    async with integration_session_maker() as session:
        row = (
            await session.execute(
                text(
                    "SELECT cardinality(user_ids), recipients_count "
                    "FROM incident_user_notices WHERE id = :id"
                ),
                {"id": notice_id},
            )
        ).one()
    assert tuple(row) == (0, 2)


@pytest.mark.parametrize(
    "assignment",
    [
        "user_ids = ARRAY[gen_random_uuid()]",
        "recipients_count = 0",
        "channels = ARRAY['sms']::varchar[]",
        'texts = \'{"ru": "a", "kk": "b", "en": "c"}\'::jsonb',
        "audience = 'all_active_users'",
        "sent_at = sent_at + interval '1 minute'",
        "sent_by = gen_random_uuid()",
        "user_ids = '{}', recipients_count = 0",
    ],
)
@_async_test
async def test_notices_refuse_every_update_but_the_erasure(
    integration_session_maker: SessionMaker, assignment: str
) -> None:
    _, _, notice_id = await _seed(integration_session_maker)

    message = await _refused(
        integration_session_maker,
        f"UPDATE incident_user_notices SET {assignment} WHERE id = :id",
        id=notice_id,
    )

    assert "only the erasure of user_ids is allowed" in message


@_async_test
async def test_the_counter_only_moves_forward(integration_session_maker: SessionMaker) -> None:
    await _seed(integration_session_maker)

    await _execute(
        integration_session_maker,
        "UPDATE incident_counter SET last_value = last_value + 1 WHERE year = 2026",
    )
    for assignment in ("last_value = 1", "last_value = last_value + 2", "year = 2027"):
        message = await _refused(
            integration_session_maker,
            f"UPDATE incident_counter SET {assignment} WHERE year = 2026",
        )
        assert "UPDATE on incident_counter is refused" in message
    assert (
        await _scalar(
            integration_session_maker,
            "SELECT last_value FROM incident_counter WHERE year = 2026",
        )
        == 2
    )


@_async_test
async def test_a_refusal_names_the_column_but_never_the_value(
    integration_session_maker: SessionMaker,
) -> None:
    incident_id, _, _ = await _seed(integration_session_maker)

    message = await _refused(
        integration_session_maker,
        "UPDATE incidents SET title = 'Another title' WHERE id = :id",
        id=incident_id,
    )

    assert "incidents.title" in message
    assert "Leaked export" not in message


@_async_test
async def test_an_unknown_status_is_refused_on_update(
    integration_session_maker: SessionMaker,
) -> None:
    incident_id, _, _ = await _seed(integration_session_maker)

    message = await _refused(
        integration_session_maker,
        "UPDATE incidents SET status = 'reopened' WHERE id = :id",
        id=incident_id,
    )

    assert "ck_incidents_status" in message
