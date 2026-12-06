"""Invitation reactions (story 20-9; `notifications.md` §6.2; BRQ-10 R1, A4, A7; BRQ-07 R9,
R10). Each subscriber calls one use case on the delivery's session; the platform inbox makes a
redelivery a no-op. Payload values arrive as JSON text."""

from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.notifications.application.dto import NotificationDeps
from app.modules.notifications.application.subscribers._creation import creation_for
from app.modules.notifications.application.use_cases.notify_invitation import (
    NotifyInvitationUseCase,
)

# Owned by invitations (`app/modules/invitations/domain/events.py`); a unit test compares the two
# so a producer change fails here.
INVITATION_SENT: Final = "invitations.invitation.sent"
INVITATION_SENT_VERSION: Final = 1

NOTIFY_INVITATION_SUBSCRIBER: Final = "notifications.notify_invitation"


def build_invitations_subscribers(deps: NotificationDeps) -> tuple[Subscriber, ...]:
    return (_InvitationSentSubscriber(deps),)


class _InvitationSentSubscriber(Subscriber):
    """`invitations.invitation.sent` -> N12 to the invitee, unless they blocked the sender."""

    name = NOTIFY_INVITATION_SUBSCRIBER
    event_name = INVITATION_SENT
    event_version = INVITATION_SENT_VERSION

    def __init__(self, deps: NotificationDeps) -> None:
        self._deps = deps

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        deps = self._deps
        payload = event.payload
        await NotifyInvitationUseCase(
            creation_for(deps, session), deps.events_for(session)
        ).execute(
            source_outbox_id=event.outbox_id,
            event_id=UUID(str(payload["event_id"])),
            sender_id=UUID(str(payload["sender_id"])),
            invitee_id=UUID(str(payload["invitee_id"])),
        )
