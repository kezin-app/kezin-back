import asyncio
from datetime import UTC, datetime
from uuid import uuid4

from app.modules.users.infrastructure.integrations.empty_event_reader import EmptyEventReader

READER = EmptyEventReader()


def test_nobody_organizes_an_upcoming_event() -> None:
    assert asyncio.run(READER.list_upcoming_event_ids_by_organizer(uuid4())) == ()


def test_an_event_id_is_unknown() -> None:
    assert asyncio.run(READER.get_event(uuid4())) is None


def test_the_methods_notifications_calls_answer_truthfully() -> None:
    assert asyncio.run(READER.get_events([uuid4()])) == {}
    assert asyncio.run(READER.get_viewer_summaries([uuid4()], uuid4(), "ru")) == {}
    assert asyncio.run(READER.list_recommended_event_ids(uuid4(), [], datetime.now(UTC), 10)) == ()
