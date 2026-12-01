"""Events invitations emits through the platform outbox (`_events.md`); registered in
`app/core/dependencies.py`. The builders arrive with the stories that emit each event."""

from typing import Final

from app.common.events.envelope import EventDefinition

INVITATION_SENT: Final = "invitations.invitation.sent"
INVITATION_SENT_VERSION: Final = 1
SENDER_RESTRICTION_APPLIED: Final = "invitations.sender_restriction.applied"
SENDER_RESTRICTION_APPLIED_VERSION: Final = 1
SENDER_RESTRICTION_LIFTED: Final = "invitations.sender_restriction.lifted"
SENDER_RESTRICTION_LIFTED_VERSION: Final = 2

INVITATIONS_EVENTS: Final = (
    EventDefinition(INVITATION_SENT, INVITATION_SENT_VERSION),
    EventDefinition(SENDER_RESTRICTION_APPLIED, SENDER_RESTRICTION_APPLIED_VERSION),
    EventDefinition(SENDER_RESTRICTION_LIFTED, SENDER_RESTRICTION_LIFTED_VERSION),
)
