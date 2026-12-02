from app.core.dependencies import MODULE_EVENTS, build_event_registry
from app.modules.invitations.domain.events import INVITATIONS_EVENTS

# `_events.md` registry: name -> version.
EMITTED = {
    "invitations.invitation.sent": 1,
    "invitations.sender_restriction.applied": 1,
    "invitations.sender_restriction.lifted": 2,
}


def test_invitations_declares_the_three_emitted_events() -> None:
    assert {event.name: event.version for event in INVITATIONS_EVENTS} == EMITTED


def test_the_events_are_registered_with_the_platform() -> None:
    assert MODULE_EVENTS["invitations"] == INVITATIONS_EVENTS
    registry = build_event_registry()
    assert all(registry.has(name, version) for name, version in EMITTED.items())
