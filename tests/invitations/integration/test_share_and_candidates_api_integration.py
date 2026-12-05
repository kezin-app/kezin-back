"""The share payload and the candidate search through the real app and database
(invitations.yaml; BRQ-07 S1, S2, S4 step 1, A1, A2, R1, R2, R4, R8, AC1-AC4, AC16)."""

from collections.abc import Iterator, Sequence
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.core.dependencies import get_event_membership_reader
from app.modules.invitations.infrastructure.persistence.sqlalchemy_models import InvitationModel
from app.modules.users.infrastructure.persistence.sqlalchemy_models import UserModel
from tests.contract_bodies import assert_matches_contract_schema
from tests.geo.integration.geo_support import headers_for, new_user
from tests.integration_helpers import AuthenticatedUser, run_db_operation
from tests.invitations.integration.support import (
    FakeEventReader,
    install_events,
    make_event_facts,
    remove_events,
)

pytestmark = pytest.mark.integration

SHARE = "/v1/invitations/share-payload"
CANDIDATES = "/v1/invitations/candidates"


class _Members:
    def __init__(self, *joined: UUID) -> None:
        self.joined = set(joined)

    async def is_joined(self, event_id: UUID, user_id: UUID) -> bool:
        return user_id in self.joined

    async def list_joined_user_ids(self, event_id: UUID) -> Sequence[UUID]:
        return list(self.joined)


@pytest.fixture
def events(integration_client: TestClient) -> Iterator[FakeEventReader]:
    reader = install_events(integration_client)
    yield reader
    remove_events(integration_client)
    integration_client.app.dependency_overrides.pop(get_event_membership_reader, None)  # type: ignore[attr-defined]


def _members(client: TestClient, *joined: UUID) -> _Members:
    members = _Members(*joined)
    client.app.dependency_overrides[get_event_membership_reader] = lambda: members  # type: ignore[attr-defined]
    return members


def _rename(user: AuthenticatedUser, name: str) -> None:
    async def write(session: Any) -> None:
        await session.execute(
            update(UserModel).where(UserModel.id == user.id).values(display_name=name)
        )
        await session.commit()

    run_db_operation(write)


def _create_link(
    client: TestClient, organizer: AuthenticatedUser, event_id: UUID
) -> dict[str, Any]:
    response = client.post(
        f"/v1/events/{event_id}/private-link", json={}, headers=headers_for(organizer)
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_a_private_event_shares_the_private_link_and_never_the_location(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    organizer = new_user(integration_client, integration_settings)
    event = events.add(make_event_facts(organizer_id=organizer.id))
    link = _create_link(integration_client, organizer, event.event_id)

    for language, marker in (("en", "invited"), ("ru", "приглашают"), ("kk", "шақырады")):
        response = integration_client.get(
            SHARE,
            params={"event_id": str(event.event_id)},
            headers=headers_for(organizer, language),
        )
        body = response.json()
        assert body["link_kind"] == "private" and body["has_link"] is True
        assert body["url"] == link["url"] and body["can_manage_link"] is True
        assert marker in body["text"] and link["url"] in body["text"]
        assert "Secret street" not in response.text and "By the door" not in response.text
        for word in ("verified", "safe", "checked", "проверено", "безопасно"):
            assert word not in body["text"].lower()


def test_candidates_are_found_by_display_name_only_with_flags(
    integration_client: TestClient, integration_settings: Any, events: FakeEventReader
) -> None:
    organizer = new_user(integration_client, integration_settings)
    joined, invited, plain = (new_user(integration_client, integration_settings) for _ in range(3))
    tag = uuid4().hex[:8]
    for user, name in ((joined, "Joined"), (invited, "Invited"), (plain, "Plain")):
        _rename(user, f"Qzx{tag} {name}")
    _rename(organizer, f"Qzx{tag} Host")
    event = events.add(make_event_facts(organizer_id=organizer.id))
    _members(integration_client, joined.id)

    async def invite(session: Any) -> None:
        from datetime import date

        session.add(
            InvitationModel(
                event_id=event.event_id,
                sender_id=organizer.id,
                recipient_id=invited.id,
                sender_local_date=date(2026, 12, 1),
            )
        )
        await session.commit()

    run_db_operation(invite)

    response = integration_client.get(
        CANDIDATES,
        params={"event_id": str(event.event_id), "query": f"qzx{tag}"},
        headers=headers_for(organizer),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert_matches_contract_schema(body, "InvitationCandidatePageResponse")
    flags = {
        item["person"]["user_id"]: (item["already_member"], item["already_invited"])
        for item in body["items"]
    }
    assert flags == {
        str(joined.id): (True, False),
        str(invited.id): (False, True),
        str(plain.id): (False, False),
    }
    assert body["pagination"]["total_items"] == 4
    assert all(
        set(item) == {"person", "already_member", "already_invited"} for item in body["items"]
    )
