from app.core.dependencies import MODULE_EVENTS, build_event_registry
from app.modules.participations.domain.events import PARTICIPATIONS_EVENTS

# `_events.md` registry: name -> version.
EMITTED = {
    "participations.join_request.created": 1,
    "participations.join_request.approved": 2,
    "participations.join_request.declined": 1,
    "participations.join_request.cancelled": 1,
    "participations.join_request.expired": 1,
    "participations.participation.joined": 1,
    "participations.participation.ended": 1,
    "participations.waitlist.joined": 1,
    "participations.waitlist.left": 1,
    "participations.waitlist.promoted": 2,
    "participations.waitlist.closed": 2,
    "participations.confirmation.confirmed": 1,
    "participations.confirmation.reset": 1,
    "participations.restriction.applied": 2,
    "participations.restriction.lifted": 2,
    "participations.event.start_snapshotted": 1,
}


def test_participations_declares_the_sixteen_emitted_events() -> None:
    assert {event.name: event.version for event in PARTICIPATIONS_EVENTS} == EMITTED


def test_the_events_are_registered_with_the_platform() -> None:
    assert MODULE_EVENTS["participations"] == PARTICIPATIONS_EVENTS
    registry = build_event_registry()
    assert all(registry.has(name, version) for name, version in EMITTED.items())
