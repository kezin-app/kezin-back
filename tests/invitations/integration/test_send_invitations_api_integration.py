"""Sending invitations and the quota through the real app and database (invitations.yaml;
BRQ-07 S4 step 1, R5, A5-A7, AC7-AC9)."""

from collections.abc import Collection, Iterator, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.dependencies import get_block_reader, get_event_membership_reader
from app.core.outbox.models import OutboxEventModel
from app.modules.invitations.domain.rules.daily_quota import sender_local_date
from app.modules.invitations.infrastructure.persistence.sqlalchemy_models import (
    InvitationCooldownModel,
    InvitationModel,
)
from tests.contract_bodies import assert_matches_contract_schema
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import run_db_operation
from tests.invitations.integration.support import (
    FakeEventReader,
    assert_code,
    install_events,
    make_event_facts,
    remove_events,
)

pytestmark = pytest.mark.integration


class _Members:
    def __init__(self, *joined: UUID) -> None:
        self.joined = set(joined)

    async def is_joined(self, event_id: UUID, user_id: UUID) -> bool:
        return user_id in self.joined

    async def list_joined_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        return list(self.joined)


class _Blocks:
    def __init__(self, *blockers: UUID) -> None:
        self.blockers = set(blockers)

    async def has_blocked_batch(
        self, pairs: Collection[tuple[UUID, UUID]]
    ) -> frozenset[tuple[UUID, UUID]]:
        return frozenset(pair for pair in pairs if pair[0] in self.blockers)


@pytest.fixture
def events(integration_client: TestClient) -> Iterator[FakeEventReader]:
    reader = install_events(integration_client)
    yield reader
    remove_events(integration_client)
    overrides = integration_client.app.dependency_overrides  # type: ignore[attr-defined]
    overrides.pop(get_event_membership_reader, None)
    overrides.pop(get_block_reader, None)


def _rows(sender: Any) -> list[tuple[UUID, bool]]:
    async def read(session: Any) -> list[tuple[UUID, bool]]:
        result = await session.execute(
            select(InvitationModel.recipient_id, InvitationModel.delivered).where(
                InvitationModel.sender_id == sender.id
            )
        )
        return [(row[0], row[1]) for row in result.all()]

    return run_db_operation(read)


def _sent_events(event_id: UUID) -> list[UUID]:
    async def read(session: Any) -> list[UUID]:
        result = await session.execute(
            select(OutboxEventModel.payload).where(
                OutboxEventModel.name == "invitations.invitation.sent"
            )
        )
        return [
            UUID(row[0]["invitee_id"])
            for row in result.all()
            if row[0]["event_id"] == str(event_id)
        ]

    return run_db_operation(read)


def test_a_batch_skips_known_recipients_stores_blockers_undelivered_and_counts_them(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    sender, member, plain, blocker = (
        new_user(integration_client, integration_settings) for _ in range(4)
    )
    event = events.add(make_event_facts(organizer_id=sender.id, type="public"))
    integration_client.app.dependency_overrides[get_event_membership_reader] = lambda: _Members(
        member.id
    )  # type: ignore[attr-defined]
    integration_client.app.dependency_overrides[get_block_reader] = lambda: _Blocks(blocker.id)  # type: ignore[attr-defined]
    headers = headers_for(sender)
    ids = [sender.id, member.id, plain.id, blocker.id, uuid4()]

    first = integration_client.post(
        "/v1/invitations",
        json={"event_id": str(event.event_id), "recipient_user_ids": [str(i) for i in ids]},
        headers=headers,
    )

    assert first.status_code == 200, first.text
    assert_matches_contract_schema(first.json(), "InvitationSendResponse")
    assert set(first.json()) == {"remaining_today", "resets_at"}
    assert first.json()["remaining_today"] == 28
    assert sorted(_rows(sender)) == sorted([(plain.id, True), (blocker.id, False)])
    assert _sent_events(event.event_id) == [plain.id]
    again = integration_client.post(
        "/v1/invitations",
        json={
            "event_id": str(event.event_id),
            "recipient_user_ids": [str(plain.id), str(blocker.id)],
        },
        headers=headers,
    )
    assert again.json()["remaining_today"] == 28
    quota = integration_client.get("/v1/invitations/quota", headers=headers).json()
    assert_matches_contract_schema(quota, "InvitationQuotaResponse")
    assert (quota["daily_limit"], quota["sent_today"], quota["remaining_today"]) == (30, 2, 28)
    assert quota["cooldown"] is None


def test_a_batch_over_the_remaining_quota_is_refused_whole(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    sender = new_user(integration_client, integration_settings)
    recipients = [new_user(integration_client, integration_settings) for _ in range(3)]
    event = events.add(make_event_facts(organizer_id=sender.id, type="public"))
    today = sender_local_date(datetime.now(UTC))

    async def fill(session: Any) -> None:
        for _ in range(28):
            session.add(
                InvitationModel(
                    event_id=uuid4(),
                    sender_id=sender.id,
                    recipient_id=uuid4(),
                    sender_local_date=today,
                )
            )
        await session.commit()

    run_db_operation(fill)

    refused = integration_client.post(
        "/v1/invitations",
        json={
            "event_id": str(event.event_id),
            "recipient_user_ids": [str(r.id) for r in recipients],
        },
        headers=headers_for(sender),
    )

    assert_code(refused, 429, "INVITATION_DAILY_LIMIT_REACHED")
    assert refused.json()["details"]["retry_at"]
    assert len(_rows(sender)) == 28
    fits = integration_client.post(
        "/v1/invitations",
        json={
            "event_id": str(event.event_id),
            "recipient_user_ids": [str(r.id) for r in recipients[:2]],
        },
        headers=headers_for(sender),
    )
    assert fits.json()["remaining_today"] == 0


def test_an_active_cooldown_refuses_sending_and_shows_in_the_quota(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    sender, other = (new_user(integration_client, integration_settings) for _ in range(2))
    event = events.add(make_event_facts(organizer_id=sender.id, type="public"))
    decision_id = uuid4()
    until = datetime.now(UTC) + timedelta(days=10)

    async def cooldown(session: Any) -> None:
        session.add(
            InvitationCooldownModel(
                user_id=sender.id, source="automated", decision_id=decision_id, until=until
            )
        )
        session.add(
            InvitationCooldownModel(
                user_id=sender.id,
                source="moderator",
                decision_id=uuid4(),
                until=until - timedelta(days=5),
            )
        )
        await session.commit()

    run_db_operation(cooldown)

    refused = integration_client.post(
        "/v1/invitations",
        json={"event_id": str(event.event_id), "recipient_user_ids": [str(other.id)]},
        headers=headers_for(sender),
    )

    assert_code(refused, 403, "INVITATION_COOLDOWN_ACTIVE")
    assert refused.json()["details"]["blocked_until"][:16] == until.isoformat()[:16]
    quota = integration_client.get("/v1/invitations/quota", headers=headers_for(sender)).json()
    assert_matches_contract_schema(quota, "InvitationQuotaResponse")
    assert quota["cooldown"]["decision_id"] == str(decision_id)
    assert _rows(sender) == []
