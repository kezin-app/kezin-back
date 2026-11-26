import asyncio
from uuid import uuid4

from app.common.contracts.organizer_event_stats import OrganizerEventStats
from app.modules.users.infrastructure.integrations.empty_organizer_event_stats_reader import (
    EmptyOrganizerEventStatsReader,
)


def test_every_requested_user_has_zero_events() -> None:
    user_ids = [uuid4(), uuid4()]

    stats = asyncio.run(EmptyOrganizerEventStatsReader().get_stats(user_ids))

    assert stats == {user_id: OrganizerEventStats(0, 0, 0, 0) for user_id in user_ids}
