"""Events participations emits through the platform outbox (`_events.md`); registered in
`app/core/dependencies.py`. The builders arrive with the stories that emit each event.

The names consumers already subscribe to keep the constants of the consumed-event placeholder
`app/common/contracts/participations_events.py` (events, invitations, requests).
"""

from typing import Final

from app.common.contracts.participations_events import (
    JOIN_REQUEST_APPROVED,
    JOIN_REQUEST_APPROVED_VERSION,
    JOIN_REQUEST_CANCELLED,
    JOIN_REQUEST_CREATED,
    JOIN_REQUEST_DECLINED,
    JOIN_REQUEST_EXPIRED,
    PARTICIPATION_ENDED,
    PARTICIPATION_ENDED_VERSION,
    PARTICIPATION_JOINED,
    PARTICIPATION_JOINED_VERSION,
    WAITLIST_CLOSED,
    WAITLIST_CLOSED_VERSION,
    WAITLIST_PROMOTED,
    WAITLIST_PROMOTED_VERSION,
)
from app.common.events.envelope import EventDefinition

WAITLIST_JOINED: Final = "participations.waitlist.joined"
WAITLIST_LEFT: Final = "participations.waitlist.left"
CONFIRMATION_CONFIRMED: Final = "participations.confirmation.confirmed"
CONFIRMATION_RESET: Final = "participations.confirmation.reset"
RESTRICTION_APPLIED: Final = "participations.restriction.applied"
RESTRICTION_LIFTED: Final = "participations.restriction.lifted"
EVENT_START_SNAPSHOTTED: Final = "participations.event.start_snapshotted"

RESTRICTION_APPLIED_VERSION: Final = 2
RESTRICTION_LIFTED_VERSION: Final = 2

PARTICIPATIONS_EVENTS: Final = (
    EventDefinition(JOIN_REQUEST_CREATED, 1),
    EventDefinition(JOIN_REQUEST_APPROVED, JOIN_REQUEST_APPROVED_VERSION),
    EventDefinition(JOIN_REQUEST_DECLINED, 1),
    EventDefinition(JOIN_REQUEST_CANCELLED, 1),
    EventDefinition(JOIN_REQUEST_EXPIRED, 1),
    EventDefinition(PARTICIPATION_JOINED, PARTICIPATION_JOINED_VERSION),
    EventDefinition(PARTICIPATION_ENDED, PARTICIPATION_ENDED_VERSION),
    EventDefinition(WAITLIST_JOINED, 1),
    EventDefinition(WAITLIST_LEFT, 1),
    EventDefinition(WAITLIST_PROMOTED, WAITLIST_PROMOTED_VERSION),
    EventDefinition(WAITLIST_CLOSED, WAITLIST_CLOSED_VERSION),
    EventDefinition(CONFIRMATION_CONFIRMED, 1),
    EventDefinition(CONFIRMATION_RESET, 1),
    EventDefinition(RESTRICTION_APPLIED, RESTRICTION_APPLIED_VERSION),
    EventDefinition(RESTRICTION_LIFTED, RESTRICTION_LIFTED_VERSION),
    EventDefinition(EVENT_START_SNAPSHOTTED, 1),
)
