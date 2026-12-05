"""`SqlAlchemyIncidentRepository` over PostgreSQL (story 23-2): the counter is gap-free and
serialises concurrent registrations, inserts read back whole, and the list filters, sorts and
pages (`incidents.md` §2; BRQ-13 S5)."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import SortingMethod
from app.modules.incidents.domain.entities import (
    Incident,
    IncidentDraft,
    IncidentListFilter,
    IncidentUserNotice,
    NewIncident,
)
from app.modules.incidents.domain.enums import (
    IncidentClassification,
    IncidentStatus,
    NoticeAudience,
    NoticeChannel,
)
from app.modules.incidents.infrastructure.persistence.sqlalchemy_models import (
    IncidentUserNoticeModel,
)
from app.modules.incidents.infrastructure.persistence.sqlalchemy_repositories import (
    SqlAlchemyIncidentRepository,
)

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
DISCOVERED = datetime(2026, 11, 25, 5, 0, tzinfo=UTC)


def _new(number: str, discovered_at: datetime, due_in: timedelta) -> NewIncident:
    return NewIncident(
        id=uuid4(),
        incident_number=number,
        draft=IncidentDraft(
            title=f"Incident {number}",
            description="An export file was reachable without a session.",
            discovered_at=discovered_at,
            responsible_person="Responsible Person",
            systems=("backend",),
            data_categories=(),
            subjects_count_estimate=None,
            consequences=None,
        ),
        registered_at=discovered_at + timedelta(minutes=10),
        registered_by=uuid4(),
        authority_due_at=discovered_at + due_in,
    )


async def _take(session_maker: SessionMaker, year: int, *, commit: bool) -> int:
    async with session_maker() as session:
        value = await SqlAlchemyIncidentRepository(session).take_next_sequence(year)
        if commit:
            await session.commit()
        else:
            await session.rollback()
        return value


def test_the_counter_starts_at_one_per_year_and_a_rollback_gives_the_number_back(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario() -> list[int]:
        return [
            await _take(integration_session_maker, 2026, commit=True),
            await _take(integration_session_maker, 2026, commit=False),
            await _take(integration_session_maker, 2026, commit=True),
            await _take(integration_session_maker, 2027, commit=True),
        ]

    assert asyncio.run(scenario()) == [1, 2, 2, 1]


def test_a_concurrent_registration_waits_for_the_counter_lock(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario() -> tuple[int, int, bool]:
        await _take(integration_session_maker, 2026, commit=True)
        async with integration_session_maker() as first:
            held = await SqlAlchemyIncidentRepository(first).take_next_sequence(2026)
            second = asyncio.create_task(_take(integration_session_maker, 2026, commit=True))
            await asyncio.sleep(0.3)
            waited = not second.done()
            await first.commit()
        return held, await second, waited

    held, after, waited = asyncio.run(scenario())

    assert (held, after) == (2, 3)
    assert waited


def test_an_inserted_incident_reads_back_open_and_undetermined(
    integration_session_maker: SessionMaker,
) -> None:
    incident = _new("INC-2026-001", DISCOVERED, timedelta(days=1))

    async def scenario() -> tuple[Incident | None, Incident | None]:
        async with integration_session_maker() as session:
            repository = SqlAlchemyIncidentRepository(session)
            await repository.insert_incident(incident)
            await session.commit()
        async with integration_session_maker() as session:
            repository = SqlAlchemyIncidentRepository(session)
            return await repository.get_incident(incident.id), await repository.get_incident(
                uuid4()
            )

    stored, missing = asyncio.run(scenario())

    assert missing is None
    assert stored is not None
    assert stored.incident_number == "INC-2026-001"
    assert stored.status is IncidentStatus.OPEN
    assert stored.classification is IncidentClassification.UNDETERMINED
    assert stored.systems == ("backend",)
    assert stored.data_categories == ()
    assert stored.authority_due_at == DISCOVERED + timedelta(days=1)


def test_the_page_filters_sorts_pages_and_refuses_an_unknown_sort_key(
    integration_session_maker: SessionMaker,
) -> None:
    # Discovered first but due last, so the two sort keys give different orders.
    early = _new("INC-2026-001", DISCOVERED, timedelta(days=3))
    late = _new("INC-2026-002", DISCOVERED + timedelta(hours=1), timedelta(hours=2))

    async def page(sort_key: str, method: SortingMethod, offset: int = 0) -> list[UUID]:
        async with integration_session_maker() as session:
            rows, total = await SqlAlchemyIncidentRepository(session).list_page(
                IncidentListFilter(status=None),
                sort_key=sort_key,
                sorting_method=method,
                offset=offset,
                limit=1 if offset else 10,
            )
            assert total == 2
            return [row.id for row in rows]

    async def scenario() -> None:
        async with integration_session_maker() as session:
            repository = SqlAlchemyIncidentRepository(session)
            await repository.insert_incident(early)
            await repository.insert_incident(late)
            await session.commit()
        assert await page("discovered_at", SortingMethod.DESC) == [late.id, early.id]
        assert await page("authority_due_at", SortingMethod.DESC) == [early.id, late.id]
        assert await page("discovered_at", SortingMethod.DESC, offset=1) == [early.id]
        async with integration_session_maker() as session:
            repository = SqlAlchemyIncidentRepository(session)
            rows, total = await repository.list_page(
                IncidentListFilter(status=IncidentStatus.CLOSED),
                sort_key="discovered_at",
                sorting_method=SortingMethod.DESC,
                offset=0,
                limit=10,
            )
            assert (list(rows), total) == ([], 0)
            with pytest.raises(InvalidSortKeyError):
                await repository.list_page(
                    IncidentListFilter(status=None),
                    sort_key="description",
                    sorting_method=SortingMethod.DESC,
                    offset=0,
                    limit=10,
                )

    asyncio.run(scenario())


def test_notices_read_back_in_sending_order_without_recipients_or_texts(
    integration_session_maker: SessionMaker,
) -> None:
    incident = _new("INC-2026-001", DISCOVERED, timedelta(days=1))
    sent = DISCOVERED + timedelta(hours=2)
    staff_id = uuid4()

    async def scenario() -> list[IncidentUserNotice]:
        async with integration_session_maker() as session:
            await SqlAlchemyIncidentRepository(session).insert_incident(incident)
            for offset, audience in ((5, "all_active_users"), (0, "listed_users")):
                session.add(
                    IncidentUserNoticeModel(
                        incident_id=incident.id,
                        audience=audience,
                        user_ids=[uuid4()] if audience == "listed_users" else [],
                        recipients_count=1 if audience == "listed_users" else 40,
                        channels=["in_app", "push"],
                        texts={"ru": "Текст", "kk": "Мәтін", "en": "Text"},
                        sent_at=sent + timedelta(minutes=offset),
                        sent_by=staff_id,
                    )
                )
            await session.commit()
        async with integration_session_maker() as session:
            return list(await SqlAlchemyIncidentRepository(session).list_user_notices(incident.id))

    first, second = asyncio.run(scenario())

    assert first.audience is NoticeAudience.LISTED_USERS
    assert first.recipients_count == 1
    assert first.channels == (NoticeChannel.IN_APP, NoticeChannel.PUSH)
    assert first.sent_by == staff_id
    assert second.audience is NoticeAudience.ALL_ACTIVE_USERS
    assert not hasattr(first, "user_ids") and not hasattr(first, "texts")


def test_steps_and_notices_of_an_incident_without_any_are_empty(
    integration_session_maker: SessionMaker,
) -> None:
    async def scenario() -> tuple[int, int]:
        async with integration_session_maker() as session:
            repository = SqlAlchemyIncidentRepository(session)
            return len(await repository.list_steps(uuid4())), len(
                await repository.list_user_notices(uuid4())
            )

    assert asyncio.run(scenario()) == (0, 0)
