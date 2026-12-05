"""`GET /v1/plans` (`plans_list_my_events`, story 18-4) through the real app, the real events,
participations, attendances and chats readers and the migrated tables, and the real-database
test of `PlanItemRepository.list_for_user` (BRQ-08 S1, A3, A10, R5, AC1, AC13; Q-PLANS-1)."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.chats.infrastructure.persistence.sqlalchemy_models import (
    ChatMessageModel,
    ChatModel,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ParticipationModel,
)
from app.modules.plans.domain.entities import PlanItem
from app.modules.plans.domain.enums import PlanItemRelation, PlanItemRole, PlanSection
from app.modules.plans.domain.rules.sections import is_listed_in_past, section_of
from app.modules.plans.infrastructure.persistence.sqlalchemy_plan_item_repository import (
    SqlAlchemyPlanItemRepository,
)
from tests.contract_bodies import assert_matches_contract_schema
from tests.error_contract import assert_error_response
from tests.factories.events import seed_event
from tests.integration_helpers import (
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
    run_db_operation,
)
from tests.plans.fakes import NOW, make_plan_item

pytestmark = pytest.mark.integration

SessionMaker = async_sessionmaker[AsyncSession]
HOUR = timedelta(hours=1)
PLANS = "/v1/plans"


@pytest.fixture()
def user(integration_client: TestClient, integration_settings: Any) -> AuthenticatedUser:
    return create_authenticated_user(integration_client, integration_settings)


def test_list_for_user_splits_sections_sorts_and_pages(
    integration_session_maker: SessionMaker,
) -> None:
    user_id = uuid4()

    def item(start: timedelta, **values: Any) -> PlanItem:
        return make_plan_item(user_id=user_id, start_at=NOW + start, **values)

    later = item(72 * HOUR)
    sooner = item(24 * HOUR)
    in_progress = item(-HOUR)
    cancelled_ahead = item(48 * HOUR, cancelled_at=NOW - HOUR)
    cancelled_started = item(-HOUR, cancelled_at=NOW - 48 * HOUR)
    ended = item(-72 * HOUR)
    organized = item(-96 * HOUR, role=PlanItemRole.ORGANIZER, relation=PlanItemRelation.ORGANIZING)
    ended_waitlisted = item(-48 * HOUR, relation=PlanItemRelation.WAITLISTED)
    ended_now = item(-2 * HOUR)  # ends exactly now: past
    cancelled_at_start = item(timedelta(0), cancelled_at=NOW - HOUR)  # starts now: past
    other_user = replace(item(36 * HOUR), user_id=uuid4())
    rows = [
        later,
        sooner,
        in_progress,
        cancelled_ahead,
        cancelled_started,
        ended,
        organized,
        ended_waitlisted,
        ended_now,
        cancelled_at_start,
        other_user,
    ]

    async def run() -> None:
        async with integration_session_maker() as session:
            repository = SqlAlchemyPlanItemRepository(session)
            for row in rows:
                await repository.upsert(row)
            await session.commit()

        async with integration_session_maker() as session:
            repository = SqlAlchemyPlanItemRepository(session)
            upcoming, upcoming_total = await repository.list_for_user(
                user_id, PlanSection.UPCOMING, NOW, descending=False, offset=0, limit=10
            )
            past, past_total = await repository.list_for_user(
                user_id, PlanSection.PAST, NOW, descending=True, offset=0, limit=10
            )
            second_page, _ = await repository.list_for_user(
                user_id, PlanSection.UPCOMING, NOW, descending=False, offset=2, limit=2
            )

        assert [i.id for i in upcoming] == [
            in_progress.id,
            sooner.id,
            cancelled_ahead.id,
            later.id,
        ]
        assert upcoming_total == 4
        assert [i.id for i in past] == [
            cancelled_at_start.id,
            cancelled_started.id,
            ended_now.id,
            ended.id,
            organized.id,
        ]
        assert past_total == 5
        for row in rows:  # the SQL split agrees with the domain rule (`sections.py`)
            if row.user_id != user_id:
                continue
            section = section_of(
                NOW, start_at=row.start_at, end_at=row.end_at, cancelled_at=row.cancelled_at
            )
            listed_upcoming = row.id in {i.id for i in upcoming}
            listed_past = row.id in {i.id for i in past}
            assert listed_upcoming == (section is PlanSection.UPCOMING)
            assert listed_past == (
                section is PlanSection.PAST and is_listed_in_past(row.role, row.relation)
            )
        assert [i.id for i in second_page] == [cancelled_ahead.id, later.id]
        assert upcoming[0] == in_progress

    asyncio.run(run())


def _seed(user_id: UUID) -> tuple[UUID, UUID, UUID]:
    """An event the user organizes with its chat and one unread message, an event they joined
    and a private event they are waitlisted on; their plan items. Returns the three event ids."""
    now = datetime.now(UTC)

    async def operation(session: Any) -> tuple[UUID, UUID, UUID]:
        organized = await seed_event(
            session, organizer_id=user_id, start_at=now + 30 * HOUR, title="Board games night"
        )
        joined = await seed_event(session, start_at=now + 50 * HOUR, title="Morning hike club")
        waitlisted = await seed_event(
            session, audience="private", start_at=now + 70 * HOUR, title="Private poetry evening"
        )
        chat = ChatModel(
            event_id=organized.id,
            organizer_id=user_id,
            event_end_at=organized.end_at,
            read_only_at=organized.end_at + timedelta(days=7),
        )
        session.add(chat)
        await session.flush()
        session.add(
            ChatMessageModel(
                chat_id=chat.id, kind="user", author_id=uuid4(), text="hello", created_at=now
            )
        )
        session.add(
            ParticipationModel(
                event_id=joined.id,
                user_id=user_id,
                status="going",
                join_path="open",
                joined_at=now,
                created_at=now,
            )
        )
        repository = SqlAlchemyPlanItemRepository(session)
        for event, role, relation in (
            (organized, PlanItemRole.ORGANIZER, PlanItemRelation.ORGANIZING),
            (joined, PlanItemRole.PARTICIPANT, PlanItemRelation.GOING),
            (waitlisted, PlanItemRole.PARTICIPANT, PlanItemRelation.WAITLISTED),
        ):
            await repository.upsert(
                make_plan_item(
                    user_id=user_id,
                    event_id=event.id,
                    role=role,
                    relation=relation,
                    start_at=event.start_at,
                    duration=event.end_at - event.start_at,
                    updated_at=now,
                )
            )
        await session.commit()
        return organized.id, joined.id, waitlisted.id

    return run_db_operation(operation)


def test_list_my_events_serves_the_contract_page(
    integration_client: TestClient, user: AuthenticatedUser
) -> None:
    organized, joined, waitlisted = _seed(user.id)

    response = integration_client.get(
        PLANS, params={"section": "upcoming"}, headers=auth_headers(user.access_token)
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "PlanItemPageResponse")
    items = {item["event"]["event_id"]: item for item in body["items"]}
    assert [item["event"]["event_id"] for item in body["items"]] == [
        str(organized),
        str(joined),
        str(waitlisted),
    ]
    assert body["pagination"]["total_items"] == 3

    own = items[str(organized)]
    assert (own["role"], own["participation_status"], own["next_action"]) == (
        "organizer",
        None,
        "none",
    )
    assert own["chat"] is not None
    assert (own["chat"]["unread_count"], own["chat"]["read_only"]) == (1, False)

    going = items[str(joined)]
    assert (going["role"], going["participation_status"]) == ("participant", "going")
    assert going["place_name"] is not None
    assert going["chat"] is None  # the event has no chat yet

    waiting = items[str(waitlisted)]
    assert waiting["participation_status"] == "waitlisted"
    assert waiting["place_name"] is None  # a private event's place is for members only (R5)
    assert waiting["chat"] is None

    past = integration_client.get(
        PLANS, params={"section": "past"}, headers=auth_headers(user.access_token)
    )
    assert past.status_code == 200
    assert past.json()["items"] == []


def test_list_my_events_passes_paging_and_sorting_through(
    integration_client: TestClient, user: AuthenticatedUser
) -> None:
    organized, joined, waitlisted = _seed(user.id)

    response = integration_client.get(
        PLANS,
        params={"section": "upcoming", "sorting_method": "desc", "limit": 2, "page_number": 1},
        headers=auth_headers(user.access_token),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["event"]["event_id"] for item in body["items"]] == [str(waitlisted), str(joined)]
    assert (body["pagination"]["total_items"], body["pagination"]["has_next"]) == (3, True)
    second = integration_client.get(
        PLANS,
        params={"section": "upcoming", "sorting_method": "desc", "limit": 2, "page_number": 2},
        headers=auth_headers(user.access_token),
    )
    assert [item["event"]["event_id"] for item in second.json()["items"]] == [str(organized)]


def test_list_my_events_rejects_another_sort_key(
    integration_client: TestClient, user: AuthenticatedUser
) -> None:
    response = integration_client.get(
        PLANS,
        params={"section": "upcoming", "sort_key": "created_at"},
        headers=auth_headers(user.access_token),
    )

    assert_error_response(response, status=422, error_code="INVALID_SORT_KEY")


def test_list_my_events_requires_a_token(integration_client: TestClient) -> None:
    response = integration_client.get(PLANS, params={"section": "upcoming"})

    assert response.status_code == 401
