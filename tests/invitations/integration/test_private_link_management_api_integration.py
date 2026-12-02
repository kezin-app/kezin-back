"""The five private-link management operations through the real app and database
(invitations.yaml; BRQ-07 S3, R3, R11, AC6, AC14, AC15)."""

from collections.abc import Iterator
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.dependencies import get_event_reader  # noqa: F401
from tests.contract_bodies import assert_matches_contract_schema
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import AuthenticatedUser
from tests.invitations.integration.support import (
    FakeEventReader,
    assert_code,
    install_events,
    make_event_facts,
    remove_events,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def events(integration_client: TestClient) -> Iterator[FakeEventReader]:
    reader = install_events(integration_client)
    yield reader
    remove_events(integration_client)


def _url(event_id: Any, suffix: str = "") -> str:
    return f"/v1/events/{event_id}/private-link{suffix}"


def _organizer_with_event(
    client: TestClient, settings: Any, events: FakeEventReader, **overrides: Any
) -> tuple[AuthenticatedUser, Any]:
    organizer = new_user(client, settings)
    event = events.add(make_event_facts(organizer_id=organizer.id, **overrides))
    return organizer, event


def test_the_organizer_creates_reads_and_the_token_is_derived(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    organizer, event = _organizer_with_event(integration_client, integration_settings, events)
    headers = headers_for(organizer)

    assert_code(
        integration_client.get(_url(event.event_id), headers=headers), 404, "PRIVATE_LINK_NOT_FOUND"
    )
    created = integration_client.post(_url(event.event_id), json={}, headers=headers)

    assert created.status_code == 201, created.text
    body = created.json()
    assert_matches_contract_schema(body, "InvitationPrivateLinkResponse")
    assert body["url"].startswith("https://kezin.kz/i/")
    assert (body["status"], body["uses_count"], body["max_uses"]) == ("active", 0, None)
    assert body["valid_until"].startswith(event.start_at.strftime("%Y-%m-%dT%H:%M"))
    again = integration_client.get(_url(event.event_id), headers=headers)
    assert again.status_code == 200
    assert again.json()["url"] == body["url"]
    assert again.json()["private_link_id"] == body["private_link_id"]


def test_a_second_active_link_is_refused(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    organizer, event = _organizer_with_event(integration_client, integration_settings, events)
    headers = headers_for(organizer)
    assert (
        integration_client.post(_url(event.event_id), json={}, headers=headers).status_code == 201
    )

    second = integration_client.post(_url(event.event_id), json={}, headers=headers)

    assert_code(second, 409, "PRIVATE_LINK_ALREADY_ACTIVE")


def test_only_the_organizer_of_a_private_event_manages_the_link(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    organizer, event = _organizer_with_event(integration_client, integration_settings, events)
    stranger = new_user(integration_client, integration_settings)
    public = events.add(make_event_facts(organizer_id=organizer.id, type="public"))

    for method, suffix in (("get", ""), ("post", ""), ("patch", ""), ("post", "/revoke")):
        response = integration_client.request(
            method.upper(),
            _url(event.event_id, suffix),
            json={"max_uses": 3} if method == "patch" else {},
            headers=headers_for(stranger),
        )
        assert_code(response, 403, "NOT_EVENT_ORGANIZER")
    assert_code(
        integration_client.post(_url(public.event_id), json={}, headers=headers_for(organizer)),
        409,
        "PRIVATE_LINK_PUBLIC_EVENT",
    )
    assert_code(
        integration_client.get(_url(uuid4()), headers=headers_for(organizer)),
        404,
        "EVENT_NOT_FOUND",
    )
    assert integration_client.get(_url(event.event_id)).status_code == 401


def test_create_refuses_an_uninvitable_started_or_badly_limited_event(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    organizer = new_user(integration_client, integration_settings)
    headers = headers_for(organizer)
    hidden = events.add(make_event_facts(organizer_id=organizer.id, state="hidden"))
    started = events.add(
        make_event_facts(organizer_id=organizer.id, start_at=hidden.start_at - timedelta(days=9))
    )
    open_event = events.add(make_event_facts(organizer_id=organizer.id))

    assert_code(
        integration_client.post(_url(hidden.event_id), json={}, headers=headers),
        409,
        "EVENT_NOT_INVITABLE",
    )
    assert_code(
        integration_client.post(_url(started.event_id), json={}, headers=headers),
        409,
        "EVENT_ALREADY_STARTED",
    )
    past = (open_event.start_at - timedelta(days=9)).isoformat()
    after_start = (open_event.start_at + timedelta(hours=1)).isoformat()
    for expires_at in (past, after_start, open_event.start_at.isoformat()):
        assert_code(
            integration_client.post(
                _url(open_event.event_id), json={"expires_at": expires_at}, headers=headers
            ),
            422,
            "PRIVATE_LINK_EXPIRY_INVALID",
        )
    assert (
        integration_client.post(
            _url(open_event.event_id), json={"max_uses": 0}, headers=headers
        ).status_code
        == 422
    )


def test_update_changes_limits_clears_them_and_keeps_uses_floor(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    organizer, event = _organizer_with_event(integration_client, integration_settings, events)
    headers = headers_for(organizer)
    expires = (event.start_at - timedelta(days=1)).isoformat()
    integration_client.post(_url(event.event_id), json={"max_uses": 5}, headers=headers)

    changed = integration_client.patch(
        _url(event.event_id), json={"expires_at": expires}, headers=headers
    )

    assert changed.status_code == 200, changed.text
    assert changed.json()["max_uses"] == 5
    assert changed.json()["valid_until"][:16] == expires[:16]
    cleared = integration_client.patch(
        _url(event.event_id), json={"expires_at": None, "max_uses": None}, headers=headers
    )
    assert (cleared.json()["expires_at"], cleared.json()["max_uses"]) == (None, None)
    assert (
        integration_client.patch(_url(event.event_id), json={}, headers=headers).status_code == 422
    )
    assert_code(
        integration_client.patch(
            _url(event.event_id),
            json={"expires_at": (event.start_at + timedelta(days=1)).isoformat()},
            headers=headers,
        ),
        422,
        "PRIVATE_LINK_EXPIRY_INVALID",
    )


def test_max_uses_below_the_counted_uses_is_refused(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    from sqlalchemy import update

    from app.modules.invitations.infrastructure.persistence.sqlalchemy_models import (
        PrivateLinkModel,
    )
    from tests.integration_helpers import run_db_operation

    organizer, event = _organizer_with_event(integration_client, integration_settings, events)
    headers = headers_for(organizer)
    link_id = integration_client.post(
        _url(event.event_id), json={"max_uses": 5}, headers=headers
    ).json()["private_link_id"]

    async def count_uses(session: Any) -> None:
        await session.execute(
            update(PrivateLinkModel).where(PrivateLinkModel.id == link_id).values(uses_count=3)
        )
        await session.commit()

    run_db_operation(count_uses)

    assert_code(
        integration_client.patch(_url(event.event_id), json={"max_uses": 2}, headers=headers),
        422,
        "PRIVATE_LINK_MAX_USES_BELOW_USES",
    )
    assert (
        integration_client.patch(
            _url(event.event_id), json={"max_uses": 3}, headers=headers
        ).status_code
        == 200
    )


def test_revoke_ends_the_link_and_a_new_one_can_be_created(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    organizer, event = _organizer_with_event(integration_client, integration_settings, events)
    headers = headers_for(organizer)
    first = integration_client.post(_url(event.event_id), json={}, headers=headers).json()

    revoked = integration_client.post(_url(event.event_id, "/revoke"), headers=headers)

    assert revoked.status_code == 200
    assert_code(
        integration_client.get(_url(event.event_id), headers=headers), 404, "PRIVATE_LINK_NOT_FOUND"
    )
    assert_code(
        integration_client.post(_url(event.event_id, "/revoke"), headers=headers),
        404,
        "PRIVATE_LINK_NOT_FOUND",
    )
    second = integration_client.post(_url(event.event_id), json={}, headers=headers)
    assert second.status_code == 201
    assert second.json()["private_link_id"] != first["private_link_id"]


def test_regenerate_replaces_the_link_with_the_limits_of_the_body(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    organizer, event = _organizer_with_event(integration_client, integration_settings, events)
    headers = headers_for(organizer)
    assert_code(
        integration_client.post(_url(event.event_id, "/regenerate"), json={}, headers=headers),
        404,
        "PRIVATE_LINK_NOT_FOUND",
    )
    first = integration_client.post(
        _url(event.event_id), json={"max_uses": 4}, headers=headers
    ).json()

    replaced = integration_client.post(
        _url(event.event_id, "/regenerate"), json={}, headers=headers
    )

    assert replaced.status_code == 201, replaced.text
    body = replaced.json()
    assert_matches_contract_schema(body, "InvitationPrivateLinkResponse")
    assert body["private_link_id"] != first["private_link_id"]
    assert body["url"] != first["url"]
    assert (body["max_uses"], body["uses_count"]) == (None, 0)
    assert (
        integration_client.get(_url(event.event_id), headers=headers).json()["url"] == body["url"]
    )
    with_limit = integration_client.post(
        _url(event.event_id, "/regenerate"), json={"max_uses": 7}, headers=headers
    )
    assert with_limit.json()["max_uses"] == 7


def test_a_link_past_the_event_start_is_expired_on_read(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    organizer, event = _organizer_with_event(integration_client, integration_settings, events)
    headers = headers_for(organizer)
    integration_client.post(_url(event.event_id), json={}, headers=headers)
    events.events[event.event_id] = make_event_facts(
        organizer_id=organizer.id,
        event_id=event.event_id,
        start_at=event.start_at - timedelta(days=30),
    )

    assert_code(
        integration_client.get(_url(event.event_id), headers=headers), 404, "PRIVATE_LINK_NOT_FOUND"
    )
    events.events[event.event_id] = event
    assert_code(
        integration_client.get(_url(event.event_id), headers=headers), 404, "PRIVATE_LINK_NOT_FOUND"
    )
