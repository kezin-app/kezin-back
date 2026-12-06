"""Producer-consumer checks of the invitation reaction (story 20-9; BRQ-10 R1, R4, A4, A7;
BRQ-07 R9, R10): the real invitations send (`POST /v1/invitations`, real `EventReader`,
membership and block readers) emits `invitations.invitation.sent`, and the notifications
subscriber turns it into N12 on the real worker. A change of the producer payload breaks these
tests."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.outbox.models import OutboxEventModel
from app.modules.blocks.infrastructure.persistence.sqlalchemy_models import BlockModel
from app.modules.notifications.infrastructure.persistence.sqlalchemy_models import (
    NotificationSettingModel,
)
from tests.factories.events import seed_event
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import AuthenticatedUser, run_db_operation
from tests.notifications.integration._reaction_support import NIGHT, NOON, deliver, of_user

pytestmark = pytest.mark.integration


def _invite(
    client: TestClient, settings: Any, *, audience: str = "public"
) -> tuple[AuthenticatedUser, AuthenticatedUser, UUID]:
    """The organizer of a real published event invites one user; returns both and the event."""
    sender = new_user(client, settings)
    invitee = new_user(client, settings)

    async def seed(session: Any) -> UUID:
        event = await seed_event(
            session,
            organizer_id=sender.id,
            audience=audience,
            title="Quiet chess evening",
            start_at=datetime.now(UTC) + timedelta(days=5),
        )
        await session.commit()
        return event.id

    event_id = run_db_operation(seed)
    response = client.post(
        "/v1/invitations",
        json={"event_id": str(event_id), "recipient_user_ids": [str(invitee.id)]},
        headers=headers_for(sender),
    )
    assert response.status_code == 200, response.text
    return sender, invitee, event_id


def _sent_events() -> list[OutboxEventModel]:
    async def read(session: Any) -> list[OutboxEventModel]:
        rows = await session.scalars(
            select(OutboxEventModel).where(OutboxEventModel.name == "invitations.invitation.sent")
        )
        return list(rows)

    return run_db_operation(read)


@pytest.mark.parametrize("audience", ["public", "private"])
def test_an_invitation_creates_n12_for_the_invitee_without_the_sender(
    integration_client: TestClient, integration_settings: Any, audience: str
) -> None:
    sender, invitee, event_id = _invite(integration_client, integration_settings, audience=audience)
    assert len(_sent_events()) == 1

    rows = deliver(integration_settings)

    [item] = of_user(rows, invitee.id)
    assert (item.type, item.variant) == ("event_invitation", None)
    assert (item.target_type, item.target_event_id, item.event_id) == ("event", event_id, event_id)
    assert item.event_title == "Quiet chess evening"
    assert item.params == {"event_title": "Quiet chess evening"}
    assert item.counts_in_badge is True
    assert item.delivery_status != "held"
    assert of_user(rows, sender.id) == []
    assert str(sender.id) not in repr(item.params)


def test_n12_is_held_for_the_morning_when_the_invitation_comes_at_night(
    integration_client: TestClient, integration_settings: Any
) -> None:
    _sender, invitee, _event_id = _invite(integration_client, integration_settings)

    [item] = of_user(deliver(integration_settings, clock=NIGHT), invitee.id)

    assert item.delivery_status == "held" and item.held_until is not None


def test_an_invitee_who_blocked_the_sender_after_the_send_gets_no_item(
    integration_client: TestClient, integration_settings: Any
) -> None:
    sender, invitee, _event_id = _invite(integration_client, integration_settings)

    async def block(session: Any) -> None:
        session.add(BlockModel(blocker_id=invitee.id, blocked_id=sender.id, created_at=NOON()))
        await session.commit()

    run_db_operation(block)

    assert of_user(deliver(integration_settings), invitee.id) == []


def test_an_invitee_with_n12_off_gets_no_item(
    integration_client: TestClient, integration_settings: Any
) -> None:
    _sender, invitee, _event_id = _invite(integration_client, integration_settings)

    async def switch_off(session: Any) -> None:
        session.add(
            NotificationSettingModel(user_id=invitee.id, type="event_invitation", enabled=False)
        )
        await session.commit()

    run_db_operation(switch_off)

    assert of_user(deliver(integration_settings), invitee.id) == []
