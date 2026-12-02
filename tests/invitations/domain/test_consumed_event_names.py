from app.common.contracts import events_events
from app.modules.events.domain import events as emitted


def test_the_consumed_event_names_and_versions_match_what_events_declares() -> None:
    declared = {event.name: event.version for event in emitted.EVENTS_EVENTS}

    assert declared[events_events.EVENT_PUBLISHED] == events_events.EVENT_PUBLISHED_VERSION
    assert declared[events_events.EVENT_CHANGED] == events_events.EVENT_CHANGED_VERSION
    assert declared[events_events.EVENT_CANCELLED] == events_events.EVENT_CANCELLED_VERSION
