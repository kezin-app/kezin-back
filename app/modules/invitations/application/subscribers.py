"""Event subscribers invitations declares (`invitations.md` §6.2). The composition root builds
them and lists them in `build_subscribers()`. Delivery is deduplicated by the platform inbox."""

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.participations_events import (
    PARTICIPATION_JOINED,
    PARTICIPATION_JOINED_VERSION,
)
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.invitations.application.use_cases.accept_invitations_on_join import (
    AcceptInvitationsOnJoinUseCase,
)
from app.modules.invitations.domain.interfaces.repositories import InvitationRepository

logger = logging.getLogger(__name__)

ACCEPT_ON_JOIN_SUBSCRIBER: Final = "invitations.accept_on_join"


class _AcceptOnJoinSubscriber(Subscriber):
    name = ACCEPT_ON_JOIN_SUBSCRIBER
    event_name = PARTICIPATION_JOINED
    event_version = PARTICIPATION_JOINED_VERSION

    def __init__(self, invitations_for: Callable[[AsyncSession], InvitationRepository]) -> None:
        self._invitations_for = invitations_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        accepted = await AcceptInvitationsOnJoinUseCase(self._invitations_for(session)).execute(
            UUID(str(payload["event_id"])),
            UUID(str(payload["user_id"])),
            datetime.fromisoformat(str(payload["joined_at"])),
        )
        logger.info("invitations_accepted_on_join outbox_id=%s count=%s", event.outbox_id, accepted)


def accept_on_join_subscriber(
    invitations_for: Callable[[AsyncSession], InvitationRepository],
) -> Subscriber:
    return _AcceptOnJoinSubscriber(invitations_for)
