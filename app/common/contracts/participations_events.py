"""Events consumed from participations. Owner: participations. Consumers: events, invitations,
requests, notifications.

Participations does not exist yet, so the events its consumers subscribe to (`_events.md`) are
declared here as consumed-event placeholders, as `reports_events.py` does for reports; nothing
emits them yet. The participations epic takes the declarations over into its own module.
"""

from typing import Final

from app.common.events.envelope import EventDefinition

PARTICIPATION_JOINED: Final = "participations.participation.joined"
PARTICIPATION_JOINED_VERSION: Final = 1
PARTICIPATION_ENDED: Final = "participations.participation.ended"
PARTICIPATION_ENDED_VERSION: Final = 1

JOIN_REQUEST_CREATED: Final = "participations.join_request.created"
JOIN_REQUEST_CREATED_VERSION: Final = 1
JOIN_REQUEST_APPROVED: Final = "participations.join_request.approved"
JOIN_REQUEST_APPROVED_VERSION: Final = 2
JOIN_REQUEST_DECLINED: Final = "participations.join_request.declined"
JOIN_REQUEST_DECLINED_VERSION: Final = 1
JOIN_REQUEST_CANCELLED: Final = "participations.join_request.cancelled"
JOIN_REQUEST_CANCELLED_VERSION: Final = 1
JOIN_REQUEST_EXPIRED: Final = "participations.join_request.expired"
JOIN_REQUEST_EXPIRED_VERSION: Final = 1
WAITLIST_PROMOTED: Final = "participations.waitlist.promoted"
WAITLIST_PROMOTED_VERSION: Final = 2
WAITLIST_CLOSED: Final = "participations.waitlist.closed"
WAITLIST_CLOSED_VERSION: Final = 2

PARTICIPATIONS_EVENTS: Final = (
    EventDefinition(PARTICIPATION_JOINED, PARTICIPATION_JOINED_VERSION),
    EventDefinition(PARTICIPATION_ENDED, PARTICIPATION_ENDED_VERSION),
    EventDefinition(JOIN_REQUEST_CREATED, JOIN_REQUEST_CREATED_VERSION),
    EventDefinition(JOIN_REQUEST_APPROVED, JOIN_REQUEST_APPROVED_VERSION),
    EventDefinition(JOIN_REQUEST_DECLINED, JOIN_REQUEST_DECLINED_VERSION),
    EventDefinition(JOIN_REQUEST_CANCELLED, JOIN_REQUEST_CANCELLED_VERSION),
    EventDefinition(JOIN_REQUEST_EXPIRED, JOIN_REQUEST_EXPIRED_VERSION),
    EventDefinition(WAITLIST_PROMOTED, WAITLIST_PROMOTED_VERSION),
    EventDefinition(WAITLIST_CLOSED, WAITLIST_CLOSED_VERSION),
)

# Emitted by participations (`participations.process_event_start`), consumed by analytics (Fill
# Rate, BRQ-06 R9). Declared and registered by participations in its own `domain/events.py`; the
# name and version live here too so analytics subscribes without importing participations.
EVENT_START_SNAPSHOTTED: Final = "participations.event.start_snapshotted"
EVENT_START_SNAPSHOTTED_VERSION: Final = 1
