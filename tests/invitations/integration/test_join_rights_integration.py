"""The join-right reader and the private-link use service over PostgreSQL (invitations.md §5.1;
BRQ-07 R3, R11, AC5; BRQ-12 4.7, A10; Q-INVITATIONS-1)."""

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.common.contracts.event_join_rights import PrivateLinkInvalid
from app.modules.invitations.infrastructure.persistence.sqlalchemy_invitation_repository import (
    SqlAlchemyInvitationRepository,
)
from app.modules.invitations.infrastructure.persistence.sqlalchemy_models import (
    InvitationModel,
    PrivateLinkModel,
    PrivateLinkRedemptionModel,
)
from app.modules.invitations.infrastructure.persistence.sqlalchemy_private_link_repository import (
    SqlAlchemyPrivateLinkRepository,
)
from app.modules.invitations.public.event_join_right_reader import InvitationsEventJoinRightReader
from app.modules.invitations.public.private_link_use_service import (
    InvitationsPrivateLinkUseService,
)
from tests.integration_helpers import run_db_operation
from tests.invitations.integration.support import FakeEventReader, make_event_facts

pytestmark = pytest.mark.integration


def _seed(
    events: FakeEventReader,
    *,
    max_uses: int | None = None,
    redeemers: int = 2,
    state: Any = "published",
) -> tuple[UUID, UUID, list[UUID]]:
    event = events.add(make_event_facts(organizer_id=uuid4(), state=state))
    users = [uuid4() for _ in range(redeemers)]
    link = PrivateLinkModel(
        event_id=event.event_id, created_by=event.organizer_id, max_uses=max_uses
    )

    async def write(session: Any) -> None:
        session.add(link)
        await session.flush()
        for user in users:
            session.add(
                PrivateLinkRedemptionModel(
                    private_link_id=link.id, user_id=user, event_id=event.event_id
                )
            )
        await session.commit()

    run_db_operation(write)
    return event.event_id, link.id, users


def _link(link_id: UUID) -> tuple[str, int, str | None]:
    async def read(session: Any) -> tuple[str, int, str | None]:
        row = (
            await session.execute(select(PrivateLinkModel).where(PrivateLinkModel.id == link_id))
        ).scalar_one()
        return row.status, row.uses_count, row.expired_reason

    return run_db_operation(read)


def _use(events: FakeEventReader, event_id: UUID, user_id: UUID, *, commit: bool = True) -> None:
    service = InvitationsPrivateLinkUseService(SqlAlchemyPrivateLinkRepository, lambda _s: events)

    async def run(session: Any) -> None:
        await service.record_join_use(session, event_id, user_id)
        if commit:
            await session.commit()

    run_db_operation(run)


def test_a_use_is_counted_once_per_user_and_the_last_use_expires_the_link() -> None:
    events = FakeEventReader()
    event_id, link_id, (first, second) = _seed(events, max_uses=2)

    _use(events, event_id, first)
    _use(events, event_id, first)
    assert _link(link_id) == ("active", 1, None)
    _use(events, event_id, second)

    assert _link(link_id) == ("expired", 2, "max_uses")
    with pytest.raises(PrivateLinkInvalid):
        _use(events, event_id, uuid4())


def test_a_user_without_a_redemption_or_on_a_frozen_event_is_refused_and_a_rollback_keeps_nothing() -> (
    None
):
    events = FakeEventReader()
    event_id, link_id, (user, _) = _seed(events)

    with pytest.raises(PrivateLinkInvalid):
        _use(events, event_id, uuid4())
    _use(events, event_id, user, commit=False)
    assert _link(link_id) == ("active", 0, None)
    events.events[event_id] = make_event_facts(
        organizer_id=uuid4(), event_id=event_id, state="hidden"
    )
    with pytest.raises(PrivateLinkInvalid):
        _use(events, event_id, user)


def _right(events: FakeEventReader, event_id: UUID, user_id: UUID) -> tuple[bool, str | None]:
    async def read(session: Any) -> tuple[bool, str | None]:
        reader = InvitationsEventJoinRightReader(
            session, events, SqlAlchemyInvitationRepository, SqlAlchemyPrivateLinkRepository
        )
        right = await reader.get_join_right(event_id, user_id)
        return right.granted, right.via

    return run_db_operation(read)


def test_a_right_comes_from_an_invitation_or_a_valid_redeemed_link_and_stops_when_frozen() -> None:
    events = FakeEventReader()
    event_id, _, (redeemer, _) = _seed(events)
    invited = uuid4()

    async def invite(session: Any) -> None:
        session.add(
            InvitationModel(
                event_id=event_id,
                sender_id=uuid4(),
                recipient_id=invited,
                sender_local_date=date.today(),
            )
        )
        await session.commit()

    run_db_operation(invite)

    assert _right(events, event_id, invited) == (True, "invitation")
    assert _right(events, event_id, redeemer) == (True, "private_link")
    assert _right(events, event_id, uuid4()) == (False, None)
    original = events.events[event_id]
    events.events[event_id] = make_event_facts(
        organizer_id=original.organizer_id, event_id=event_id, state="hidden"
    )
    assert _right(events, event_id, redeemer) == (False, None)
    assert _right(events, event_id, invited) == (False, None)
    events.events[event_id] = make_event_facts(
        organizer_id=original.organizer_id,
        event_id=event_id,
        start_at=datetime.now(UTC) - timedelta(hours=1),
    )
    assert _right(events, event_id, redeemer) == (False, None)
