import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.modules.users.infrastructure.integrations.empty_event_reader import EmptyEventReader

READER = EmptyEventReader()


def test_nobody_organizes_an_upcoming_event() -> None:
    assert asyncio.run(READER.list_upcoming_event_ids_by_organizer(uuid4())) == ()


def test_an_event_id_is_unknown() -> None:
    assert asyncio.run(READER.get_event(uuid4())) is None


@pytest.mark.parametrize(
    "call",
    [
        lambda: READER.get_events([uuid4()]),
        lambda: READER.get_viewer_summaries([uuid4()], uuid4(), "ru"),
        lambda: READER.list_recommended_event_ids(uuid4(), [], datetime.now(UTC), 10),
    ],
)
def test_methods_users_does_not_call_name_the_events_epic(call) -> None:
    with pytest.raises(NotImplementedError, match="events epic"):
        asyncio.run(call())
