"""Received invitations, silent decline and acceptance on join (invitations.yaml; BRQ-07 S4
steps 2-3, R9, 4.6, AC13). The join event is emitted through the platform test helper with the
placeholder declaration; epic 15 adds the real producer-consumer test."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.dependencies import build_event_registry, build_module_jobs, build_subscribers
from app.modules.invitations.infrastructure.persistence.sqlalchemy_models import InvitationModel
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import AuthenticatedUser, run_db_operation
from tests.invitations.integration.support import (
    assert_code,
    install_events,
    make_event_facts,
    remove_events,
)
from tests.outbox_harness import OutboxHarness

pytestmark = pytest.mark.integration


def _invite(
    event_id: UUID, sender: UUID, recipient: UUID, *, delivered: bool = True, status: str = "sent"
) -> UUID:
    invitation = InvitationModel(
        event_id=event_id,
        sender_id=sender,
        recipient_id=recipient,
        delivered=delivered,
        status=status,
        sender_local_date=date(2026, 12, 1),
    )

    async def write(session: Any) -> None:
        session.add(invitation)
        await session.commit()

    run_db_operation(write)
    return invitation.id


def _statuses(recipient: UUID) -> dict[UUID, str]:
    async def read(session: Any) -> dict[UUID, str]:
        rows = await session.execute(
            select(InvitationModel.id, InvitationModel.status).where(
                InvitationModel.recipient_id == recipient
            )
        )
        return {row[0]: row[1] for row in rows.all()}

    return run_db_operation(read)


def test_the_list_shows_only_active_delivered_invitations_of_events_not_started(
    integration_client: TestClient, integration_settings: Any
) -> None:
    sender, me = (
        new_user(integration_client, integration_settings),
        new_user(integration_client, integration_settings),
    )
    reader = install_events(integration_client)
    try:
        future = reader.add(make_event_facts(organizer_id=sender.id))
        started = reader.add(
            make_event_facts(organizer_id=sender.id, start_at=datetime.now(UTC) - timedelta(days=1))
        )
        shown = _invite(future.event_id, sender.id, me.id)
        _invite(future.event_id, uuid4(), me.id, delivered=False)
        _invite(future.event_id, uuid4(), me.id, status="reported")
        _invite(started.event_id, sender.id, me.id)

        response = integration_client.get("/v1/invitations/received", headers=headers_for(me))
        filtered = integration_client.get(
            "/v1/invitations/received",
            params={"event_id": str(uuid4())},
            headers=headers_for(me),
        )
        bad_key = integration_client.get(
            "/v1/invitations/received", params={"sort_key": "status"}, headers=headers_for(me)
        )
    finally:
        remove_events(integration_client)

    assert [item["invitation_id"] for item in response.json()["items"]] == [str(shown)]
    assert response.json()["items"][0]["sender"]["user_id"] == str(sender.id)
    assert filtered.json()["items"] == []
    assert_code(bad_key, 422, "INVALID_SORT_KEY")


def test_decline_is_silent_one_way_and_only_for_the_recipient(
    integration_client: TestClient, integration_settings: Any
) -> None:
    sender, me, other = (new_user(integration_client, integration_settings) for _ in range(3))
    event_id = uuid4()
    mine = _invite(event_id, sender.id, me.id)
    hidden = _invite(event_id, uuid4(), me.id, delivered=False)
    decline = lambda user, invitation: integration_client.post(  # noqa: E731
        f"/v1/invitations/{invitation}/decline", headers=headers_for(user)
    )

    assert_code(decline(other, mine), 404, "INVITATION_NOT_FOUND")
    assert_code(decline(me, hidden), 404, "INVITATION_NOT_FOUND")
    assert decline(me, mine).status_code == 200
    assert_code(decline(me, mine), 409, "INVITATION_NOT_ACTIVE")
    assert _statuses(me.id)[mine] == "declined"


def test_a_join_event_accepts_every_sent_invitation_of_that_event_and_user_once(
    integration_client: TestClient, integration_settings: Any
) -> None:
    me: AuthenticatedUser = new_user(integration_client, integration_settings)
    event_id, other_event = uuid4(), uuid4()
    first = _invite(event_id, uuid4(), me.id)
    second = _invite(event_id, uuid4(), me.id)
    declined = _invite(event_id, uuid4(), me.id, status="declined")
    elsewhere = _invite(other_event, uuid4(), me.id)
    payload = {
        "participation_id": str(uuid4()),
        "event_id": str(event_id),
        "user_id": str(me.id),
        "join_path": "direct",
        "joined_at": datetime.now(UTC).isoformat(),
        "event_start_at": (datetime.now(UTC) + timedelta(days=2)).isoformat(),
    }

    async def scenario() -> None:
        async with OutboxHarness(
            integration_settings,
            events=build_event_registry(),
            subscribers=build_subscribers(),
            jobs=build_module_jobs(),
        ) as harness:
            for _ in range(2):
                await harness.emit(
                    uuid4(), name="participations.participation.joined", payload=payload
                )
            await harness.run_until_idle()
            assert await harness.count("outbox_dead_letters") == 0

    asyncio.run(scenario())

    statuses = _statuses(me.id)
    assert (statuses[first], statuses[second]) == ("accepted", "accepted")
    assert (statuses[declined], statuses[elsewhere]) == ("declined", "sent")
