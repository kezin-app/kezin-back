"""`GET /v1/plans/badge` (`plans_get_badge`, story 18-7) through the real app, the real events,
participations and chats readers and the migrated tables (BRQ-08 R7, AC12; BRQ-09 R4)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.modules.chats.infrastructure.persistence.sqlalchemy_models import (
    ChatMessageModel,
    ChatModel,
)
from app.modules.participations.infrastructure.persistence.sqlalchemy_models import (
    ParticipationModel,
)
from app.modules.plans.domain.enums import PlanItemRelation, PlanItemRole
from app.modules.plans.infrastructure.persistence.sqlalchemy_plan_item_repository import (
    SqlAlchemyPlanItemRepository,
)
from tests.contract_bodies import assert_matches_contract_schema
from tests.factories.events import seed_event
from tests.integration_helpers import (
    AuthenticatedUser,
    auth_headers,
    create_authenticated_user,
    run_db_operation,
)
from tests.plans.fakes import make_plan_item

pytestmark = pytest.mark.integration

HOUR = timedelta(hours=1)
BADGE = "/v1/plans/badge"


@pytest.fixture()
def user(integration_client: TestClient, integration_settings: Any) -> AuthenticatedUser:
    return create_authenticated_user(integration_client, integration_settings)


def _seed(user_id: UUID) -> None:
    """An event the user organizes (2 unread), one they joined (1 unread) and one they are
    waitlisted on (3 messages, not theirs to read); each with its chat and plan item."""
    now = datetime.now(UTC)

    async def operation(session: Any) -> None:
        organized = await seed_event(session, organizer_id=user_id, start_at=now + 30 * HOUR)
        joined = await seed_event(session, start_at=now + 50 * HOUR)
        waitlisted = await seed_event(session, start_at=now + 70 * HOUR)
        for event, organizer_id, messages in (
            (organized, user_id, 2),
            (joined, joined.organizer_id, 1),
            (waitlisted, waitlisted.organizer_id, 3),
        ):
            chat = ChatModel(
                event_id=event.id,
                organizer_id=organizer_id,
                event_end_at=event.end_at,
                read_only_at=event.end_at + timedelta(days=7),
            )
            session.add(chat)
            await session.flush()
            for index in range(messages):
                session.add(
                    ChatMessageModel(
                        chat_id=chat.id,
                        kind="user",
                        author_id=uuid4(),
                        text=f"message {index}",
                        created_at=now,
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

    run_db_operation(operation)


def test_get_badge_sums_the_unread_of_the_chat_eligible_events(
    integration_client: TestClient, user: AuthenticatedUser
) -> None:
    _seed(user.id)

    response = integration_client.get(BADGE, headers=auth_headers(user.access_token))

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "PlanBadgeResponse")
    assert body == {"unread_chat_messages": 3}


def test_get_badge_is_zero_without_items(
    integration_client: TestClient, user: AuthenticatedUser
) -> None:
    response = integration_client.get(BADGE, headers=auth_headers(user.access_token))

    assert response.status_code == 200, response.text
    assert response.json() == {"unread_chat_messages": 0}


def test_get_badge_requires_a_token(integration_client: TestClient) -> None:
    assert integration_client.get(BADGE).status_code == 401
