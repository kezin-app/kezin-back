import asyncio
from uuid import uuid4

import pytest

from app.common.contracts.event_membership import UserActiveParticipationCounts
from app.modules.users.infrastructure.integrations.empty_event_membership_reader import (
    EmptyEventMembershipReader,
)

READER = EmptyEventMembershipReader()


def test_a_user_has_no_active_participations() -> None:
    assert asyncio.run(READER.count_user_active(uuid4())) == UserActiveParticipationCounts(0, 0, 0)


def test_no_event_has_participation_counts() -> None:
    assert asyncio.run(READER.get_counts([uuid4()])) == {}


@pytest.mark.parametrize(
    "call",
    [
        lambda: READER.is_joined(uuid4(), uuid4()),
        lambda: READER.get_viewer_relation(uuid4(), uuid4()),
        lambda: READER.get_user_relations(uuid4(), [uuid4()]),
        lambda: READER.list_joined_user_ids(uuid4()),
        lambda: READER.list_waitlisted_user_ids(uuid4()),
        lambda: READER.list_participants(uuid4()),
        lambda: READER.count_joined(uuid4()),
        lambda: READER.count_confirmations(uuid4()),
        lambda: READER.get_going_counts_at_start([uuid4()]),
        lambda: READER.get_join_availability([uuid4()], uuid4()),
    ],
)
def test_methods_users_does_not_call_name_the_participations_epic(call) -> None:
    with pytest.raises(NotImplementedError, match="participations epic"):
        asyncio.run(call())
