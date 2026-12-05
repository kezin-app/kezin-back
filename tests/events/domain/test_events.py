"""The events the events module declares (`_events.md`): 14 emitted, `data_purged` reserved."""

from pathlib import Path

from app.common.contracts.participations_events import PARTICIPATIONS_EVENTS
from app.common.contracts.places_events import PLACES_EVENTS
from app.common.events.registry import EventRegistry
from app.core.dependencies import MODULE_EVENTS, build_event_registry
from app.modules.events.domain.events import (
    EVENT_DATA_PURGED,
    EVENTS_EVENTS,
    RESERVED_EVENTS,
)
from app.modules.media.domain.events import MEDIA_EVENTS

APP_DIR = Path(__file__).resolve().parents[3] / "app"
DECLARATION_FILES = {Path("modules/events/domain/events.py")}
# Consumers may subscribe to the reserved event (chats CAP-2); none of them emits it.
CONSUMER_FILES = {
    Path("common/contracts/events_events.py"),
    Path("modules/chats/application/subscribers.py"),
}

# `_events.md` registry: name -> version.
EMITTED = {
    "events.event.published": 2,
    "events.event.review_requested": 2,
    "events.event.review_declined": 1,
    "events.event.changed": 2,
    "events.event.hidden": 2,
    "events.event.unpublished": 2,
    "events.event.cancelled": 2,
    "events.event.started": 1,
    "events.event.completed": 1,
    "events.event.deleted": 1,
    "events.event.place_hours_conflict_detected": 1,
    "events.event.photo_removed": 1,
    "events.event.data_purged": 1,
    "events.moderation_action.rejected": 1,
}
CONSUMED_PLACEHOLDERS = {
    "participations.participation.joined": 1,
    "participations.participation.ended": 1,
    "participations.join_request.created": 1,
    "participations.join_request.approved": 2,
    "participations.join_request.declined": 1,
    "participations.join_request.cancelled": 1,
    "participations.join_request.expired": 1,
    "participations.waitlist.promoted": 2,
    "participations.waitlist.closed": 2,
    "media.media.rejected": 1,  # declared by the media module
    "media.media.hidden": 1,
    "media.media.restored": 1,
    "places.place.updated": 1,
    "places.place.archived": 1,
}


def test_the_module_declares_the_fourteen_emitted_events_with_their_versions() -> None:
    assert {event.name: event.version for event in EVENTS_EVENTS} == EMITTED
    assert len(EVENTS_EVENTS) == 14


def test_the_consumed_event_placeholders_carry_the_registry_versions() -> None:
    placeholders = (*PARTICIPATIONS_EVENTS, *MEDIA_EVENTS, *PLACES_EVENTS)

    declared = {
        event.name: event.version for event in placeholders if event.name != "media.media.rejected"
    }

    assert declared == {
        name: version
        for name, version in CONSUMED_PLACEHOLDERS.items()
        if name != "media.media.rejected"
    }


def test_the_events_are_registered_under_their_module() -> None:
    assert MODULE_EVENTS["events"] is EVENTS_EVENTS
    registry: EventRegistry = build_event_registry()

    for name, version in {**EMITTED, **CONSUMED_PLACEHOLDERS}.items():
        assert registry.has(name, version), name


def test_data_purged_is_reserved_and_no_code_path_names_it() -> None:
    assert RESERVED_EVENTS == {EVENT_DATA_PURGED}

    for source in APP_DIR.rglob("*.py"):
        relative = source.relative_to(APP_DIR)
        if relative in DECLARATION_FILES:
            continue
        text = source.read_text(encoding="utf-8")
        if relative in CONSUMER_FILES:
            assert "DomainEvent(" not in text, source
            assert ".emit(" not in text, source
            continue
        assert "event.data_purged" not in text, source
        assert "EVENT_DATA_PURGED" not in text, source
