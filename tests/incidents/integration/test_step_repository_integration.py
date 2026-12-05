"""The step methods of `SqlAlchemyIncidentRepository` over PostgreSQL (story 23-3): the row lock
serialises writers of one incident, a step reads back whole, and the lifecycle update writes only
the columns it is given (`incidents.md` §2-3)."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.incidents.domain.entities import (
    Incident,
    IncidentDraft,
    IncidentStep,
    NewIncident,
)
from app.modules.incidents.domain.enums import (
    IncidentClassification,
    IncidentStatus,
    IncidentStepKind,
)
from app.modules.incidents.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyIncidentRepository,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
DISCOVERED = datetime(2026, 11, 25, 5, 0, tzinfo=UTC)


def _new() -> NewIncident:
    return NewIncident(
        id=uuid4(),
        incident_number=f"INC-2026-{uuid4().int % 900 + 100}",
        draft=IncidentDraft(
            title="Incident",
            description="An export file was reachable without a session.",
            discovered_at=DISCOVERED,
            responsible_person="Responsible Person",
            systems=("backend",),
            data_categories=(),
            subjects_count_estimate=None,
            consequences=None,
        ),
        registered_at=DISCOVERED + timedelta(minutes=10),
        registered_by=uuid4(),
        authority_due_at=DISCOVERED + timedelta(days=1),
    )


async def _insert(session_maker: SessionMaker) -> NewIncident:
    incident = _new()
    async with session_maker() as session:
        await SqlAlchemyIncidentRepository(session).insert_incident(incident)
        await session.commit()
    return incident


def test_a_step_and_the_lifecycle_update_read_back(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario() -> tuple[Incident | None, list[IncidentStep], Incident | None]:
        incident = await _insert(integration_session_maker)
        step = IncidentStep(
            id=uuid4(),
            incident_id=incident.id,
            kind=IncidentStepKind.ASSESS,
            done_at=DISCOVERED + timedelta(hours=1),
            note="Assessed",
            evidence_ref="ticket-7",
            classification=IncidentClassification.PERSONAL_DATA_BREACH,
            recorded_by=uuid4(),
            recorded_at=DISCOVERED + timedelta(hours=2),
        )
        async with integration_session_maker() as session:
            repository = SqlAlchemyIncidentRepository(session)
            locked = await repository.get_incident_for_update(incident.id)
            await repository.insert_step(step)
            await repository.update_lifecycle(
                incident.id,
                status=IncidentStatus.CONTAINED,
                classification=IncidentClassification.PERSONAL_DATA_BREACH,
                authority_notified_at=None,
            )
            await session.commit()
        async with integration_session_maker() as session:
            repository = SqlAlchemyIncidentRepository(session)
            steps = list(await repository.list_steps(incident.id))
            stored = await repository.get_incident(incident.id)
        assert steps == [step]
        return locked, steps, stored

    locked, _, stored = asyncio.run(scenario())

    assert locked is not None and locked.status is IncidentStatus.OPEN
    assert stored is not None
    assert stored.status is IncidentStatus.CONTAINED
    assert stored.classification is IncidentClassification.PERSONAL_DATA_BREACH
    assert stored.authority_notified_at is None


def test_authority_notified_at_is_written_only_when_given(
    integration_session_maker: SessionMaker,
) -> None:
    notified_at = DISCOVERED + timedelta(hours=5)

    async def scenario() -> Incident | None:
        incident = await _insert(integration_session_maker)
        async with integration_session_maker() as session:
            repository = SqlAlchemyIncidentRepository(session)
            await repository.update_lifecycle(
                incident.id,
                status=IncidentStatus.CONTAINED,
                classification=None,
                authority_notified_at=None,
            )
            await repository.update_lifecycle(
                incident.id,
                status=IncidentStatus.AUTHORITY_NOTIFIED,
                classification=None,
                authority_notified_at=notified_at,
            )
            await session.commit()
        async with integration_session_maker() as session:
            return await SqlAlchemyIncidentRepository(session).get_incident(incident.id)

    stored = asyncio.run(scenario())

    assert stored is not None
    assert stored.status is IncidentStatus.AUTHORITY_NOTIFIED
    assert stored.classification is IncidentClassification.UNDETERMINED
    assert stored.authority_notified_at == notified_at


def test_the_database_refuses_a_backward_status(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario() -> None:
        incident = await _insert(integration_session_maker)
        async with integration_session_maker() as session:
            repository = SqlAlchemyIncidentRepository(session)
            await repository.update_lifecycle(
                incident.id,
                status=IncidentStatus.CONTAINED,
                classification=None,
                authority_notified_at=None,
            )
            await session.commit()
        async with integration_session_maker() as session:
            await SqlAlchemyIncidentRepository(session).update_lifecycle(
                incident.id,
                status=IncidentStatus.OPEN,
                classification=None,
                authority_notified_at=None,
            )

    with pytest.raises(DBAPIError):
        asyncio.run(scenario())


def test_a_second_writer_waits_for_the_incident_row_lock(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario() -> bool:
        incident = await _insert(integration_session_maker)

        async def second_writer() -> None:
            async with integration_session_maker() as session:
                await SqlAlchemyIncidentRepository(session).get_incident_for_update(incident.id)
                await session.commit()

        async with integration_session_maker() as first:
            await SqlAlchemyIncidentRepository(first).get_incident_for_update(incident.id)
            second = asyncio.create_task(second_writer())
            await asyncio.sleep(0.3)
            waited = not second.done()
            await first.commit()
        await second
        return waited

    assert asyncio.run(scenario())


def test_an_unknown_incident_is_not_locked(integration_session_maker: SessionMaker) -> None:
    async def scenario() -> Incident | None:
        async with integration_session_maker() as session:
            return await SqlAlchemyIncidentRepository(session).get_incident_for_update(uuid4())

    assert asyncio.run(scenario()) is None
