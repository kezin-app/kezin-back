"""Preview and redeem of a private link through the real app and database (invitations.yaml;
BRQ-07 S3 step 3, S5, R3, R6, R11, A3, AC5, AC6, AC10, AC11, AC15; BRQ-12 A9, A11, AC8)."""

from collections.abc import Iterator
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app.core.dependencies import get_block_reader
from app.modules.invitations.infrastructure.persistence.sqlalchemy_models import (
    PrivateLinkModel,
    PrivateLinkRedemptionModel,
)
from tests.contract_bodies import assert_matches_contract_schema
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import AuthenticatedUser, run_db_operation
from tests.invitations.integration.support import (
    FakeEventReader,
    assert_code,
    install_events,
    make_event_facts,
    remove_events,
)

pytestmark = pytest.mark.integration

PREVIEW = "/v1/private-links/preview"
REDEEM = "/v1/private-links/redeem"


@pytest.fixture
def events(integration_client: TestClient) -> Iterator[FakeEventReader]:
    reader = install_events(integration_client)
    yield reader
    remove_events(integration_client)
    integration_client.app.dependency_overrides.pop(get_block_reader, None)  # type: ignore[attr-defined]


def _link(
    client: TestClient, settings: Any, events: FakeEventReader, **limits: Any
) -> tuple[AuthenticatedUser, Any, str, UUID]:
    organizer = new_user(client, settings)
    event = events.add(make_event_facts(organizer_id=organizer.id))
    response = client.post(
        f"/v1/events/{event.event_id}/private-link", json=limits, headers=headers_for(organizer)
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return organizer, event, body["url"].rsplit("/", 1)[1], UUID(body["private_link_id"])


def _row(link_id: UUID) -> dict[str, Any]:
    async def read(session: Any) -> dict[str, Any]:
        model = (
            await session.execute(select(PrivateLinkModel).where(PrivateLinkModel.id == link_id))
        ).scalar_one()
        return {"status": model.status, "reason": model.expired_reason, "uses": model.uses_count}

    return run_db_operation(read)


def _set(link_id: UUID, **values: Any) -> None:
    async def write(session: Any) -> None:
        await session.execute(
            update(PrivateLinkModel).where(PrivateLinkModel.id == link_id).values(**values)
        )
        await session.commit()

    run_db_operation(write)


def _redemptions(link_id: UUID) -> int:
    async def count(session: Any) -> int:
        return (
            await session.execute(
                select(func.count()).where(PrivateLinkRedemptionModel.private_link_id == link_id)
            )
        ).scalar_one()

    return run_db_operation(count)


def test_a_guest_previews_only_the_restricted_view(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    _, event, token, link_id = _link(integration_client, integration_settings, events)

    response = integration_client.post(PREVIEW, json={"token": token})

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "InvitationPrivateLinkActivePreview")
    assert set(body) == {
        "state",
        "title",
        "start_date",
        "start_at",
        "organizer_display_name",
        "is_private",
    }
    assert (body["state"], body["is_private"], body["title"]) == ("active", True, event.title)
    assert str(event.event_id) not in response.text
    assert "Secret street" not in response.text and "By the door" not in response.text
    assert _row(link_id)["uses"] == 0


@pytest.mark.parametrize(
    "token", ["a" * 43, "A" * 16, "x" * 128, "tooshort-token-16c", "spaces are not allowed!!!"]
)
def test_a_malformed_or_forged_token_is_gone_or_unprocessable(
    integration_client: TestClient, events: FakeEventReader, token: str
) -> None:
    response = integration_client.post(PREVIEW, json={"token": token})

    if "!" in token or " " in token:
        assert response.status_code == 422
    else:
        assert_code(response, 410, "PRIVATE_LINK_INVALID")
    assert integration_client.post(PREVIEW, json={"token": "short"}).status_code == 422


def test_a_changed_token_is_refused_like_an_unknown_one(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    _, _, token, _ = _link(integration_client, integration_settings, events)
    flipped = token[:-1] + ("A" if token[-1] != "A" else "B")

    assert_code(
        integration_client.post(PREVIEW, json={"token": flipped}), 410, "PRIVATE_LINK_INVALID"
    )


def test_ended_links_are_gone_and_lazy_expiry_is_recorded(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    organizer, event, token, link_id = _link(integration_client, integration_settings, events)
    headers = headers_for(organizer)
    base = f"/v1/events/{event.event_id}/private-link"

    # expired by time
    _set(link_id, expires_at=event.start_at - timedelta(days=30))
    assert_code(
        integration_client.post(PREVIEW, json={"token": token}), 410, "PRIVATE_LINK_INVALID"
    )
    assert _row(link_id) == {"status": "expired", "reason": "expires_at", "uses": 0}

    # replaced
    new = integration_client.post(base, json={"max_uses": 1}, headers=headers).json()
    new_token = new["url"].rsplit("/", 1)[1]
    new_id = UUID(new["private_link_id"])
    integration_client.post(f"{base}/regenerate", json={}, headers=headers)
    assert_code(
        integration_client.post(PREVIEW, json={"token": new_token}), 410, "PRIVATE_LINK_INVALID"
    )
    assert _row(new_id)["status"] == "replaced"

    # exhausted
    current = integration_client.get(base, headers=headers).json()
    current_id = UUID(current["private_link_id"])
    _set(current_id, max_uses=2, uses_count=2)
    assert_code(
        integration_client.post(PREVIEW, json={"token": current["url"].rsplit("/", 1)[1]}),
        410,
        "PRIVATE_LINK_INVALID",
    )
    assert _row(current_id) == {"status": "expired", "reason": "max_uses", "uses": 2}


def test_a_revoked_link_is_gone(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    organizer, event, token, link_id = _link(integration_client, integration_settings, events)
    integration_client.post(
        f"/v1/events/{event.event_id}/private-link/revoke", headers=headers_for(organizer)
    )

    assert_code(
        integration_client.post(PREVIEW, json={"token": token}), 410, "PRIVATE_LINK_INVALID"
    )
    assert _row(link_id)["status"] == "revoked"


def test_a_started_event_expires_the_link(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    organizer, event, token, link_id = _link(integration_client, integration_settings, events)
    events.events[event.event_id] = make_event_facts(
        organizer_id=organizer.id,
        event_id=event.event_id,
        start_at=event.start_at - timedelta(days=30),
    )

    assert_code(
        integration_client.post(PREVIEW, json={"token": token}), 410, "PRIVATE_LINK_INVALID"
    )
    assert _row(link_id) == {"status": "expired", "reason": "event_started", "uses": 0}


def test_a_frozen_event_refuses_without_a_write_and_works_again_after_a_resume(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    organizer, event, token, link_id = _link(integration_client, integration_settings, events)
    user = new_user(integration_client, integration_settings)

    for state in ("hidden", "under_review", "draft"):
        events.events[event.event_id] = make_event_facts(
            organizer_id=organizer.id,
            event_id=event.event_id,
            state=state,  # type: ignore[arg-type]
        )
        assert_code(
            integration_client.post(PREVIEW, json={"token": token}), 410, "PRIVATE_LINK_INVALID"
        )
        assert_code(
            integration_client.post(REDEEM, json={"token": token}, headers=headers_for(user)),
            410,
            "PRIVATE_LINK_INVALID",
        )
        assert _row(link_id)["status"] == "active"
    events.events[event.event_id] = event
    assert integration_client.post(PREVIEW, json={"token": token}).status_code == 200


def test_a_cancelled_event_gives_the_title_only_variant(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    organizer, event, token, link_id = _link(integration_client, integration_settings, events)
    user = new_user(integration_client, integration_settings)
    events.events[event.event_id] = make_event_facts(
        organizer_id=organizer.id, event_id=event.event_id, state="cancelled"
    )

    preview = integration_client.post(PREVIEW, json={"token": token})
    redeem = integration_client.post(REDEEM, json={"token": token}, headers=headers_for(user))

    for response in (preview, redeem):
        assert response.status_code == 200, response.text
        assert_matches_contract_schema(response.json(), "InvitationPrivateLinkCancelledPreview")
        assert response.json() == {"state": "cancelled", "title": event.title, "is_private": True}
    assert _row(link_id) == {"status": "expired", "reason": "event_cancelled", "uses": 0}
    assert _redemptions(link_id) == 0


def test_redeem_records_one_join_right_and_counts_no_use(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    _, event, token, link_id = _link(integration_client, integration_settings, events, max_uses=1)
    user = new_user(integration_client, integration_settings)

    first = integration_client.post(REDEEM, json={"token": token}, headers=headers_for(user))
    second = integration_client.post(REDEEM, json={"token": token}, headers=headers_for(user))

    for response in (first, second):
        assert response.status_code == 200, response.text
        body = response.json()
        assert_matches_contract_schema(body, "InvitationPrivateLinkAccepted")
        assert body["already_member"] is False
        assert body["event"]["event_id"] == str(event.event_id)
    assert _redemptions(link_id) == 1
    assert _row(link_id) == {"status": "active", "reason": None, "uses": 0}
    other = new_user(integration_client, integration_settings)
    assert (
        integration_client.post(
            REDEEM, json={"token": token}, headers=headers_for(other)
        ).status_code
        == 200
    )
    assert _redemptions(link_id) == 2


def test_the_organizer_is_already_a_member_and_gets_no_redemption(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    organizer, _, token, link_id = _link(integration_client, integration_settings, events)

    response = integration_client.post(
        REDEEM, json={"token": token}, headers=headers_for(organizer)
    )

    assert response.status_code == 200
    assert response.json()["already_member"] is True
    assert _redemptions(link_id) == 0


class _OrganizerBlocksEveryone:
    async def has_blocked(self, blocker_id: UUID, blocked_id: UUID) -> bool:
        return True


def test_an_organizer_block_gives_event_not_found(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    _, _, token, link_id = _link(integration_client, integration_settings, events)
    user = new_user(integration_client, integration_settings)
    integration_client.app.dependency_overrides[get_block_reader] = _OrganizerBlocksEveryone  # type: ignore[attr-defined]

    response = integration_client.post(REDEEM, json={"token": token}, headers=headers_for(user))

    assert_code(response, 404, "EVENT_NOT_FOUND")
    assert _redemptions(link_id) == 0


def test_redeem_needs_a_signed_in_user_and_an_unknown_token_is_gone(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    user = new_user(integration_client, integration_settings)

    assert integration_client.post(REDEEM, json={"token": "a" * 43}).status_code == 401
    assert_code(
        integration_client.post(REDEEM, json={"token": "a" * 43}, headers=headers_for(user)),
        410,
        "PRIVATE_LINK_INVALID",
    )
    assert uuid4()
