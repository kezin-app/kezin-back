"""Event subscribers invitations declares (`invitations.md` §6.2). The composition root builds
them and lists them in `build_subscribers()`. Delivery is deduplicated by the platform inbox."""

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.events_events import (
    EVENT_CANCELLED,
    EVENT_CANCELLED_VERSION,
    EVENT_CHANGED,
    EVENT_CHANGED_VERSION,
    EVENT_PUBLISHED,
    EVENT_PUBLISHED_VERSION,
)
from app.common.contracts.participations_events import (
    PARTICIPATION_JOINED,
    PARTICIPATION_JOINED_VERSION,
)
from app.common.events.envelope import EventEnvelope
from app.common.events.outbox import EventOutbox
from app.common.events.subscriber import Subscriber
from app.modules.invitations.application.use_cases.accept_invitations_on_join import (
    AcceptInvitationsOnJoinUseCase,
)
from app.modules.invitations.application.use_cases.expire_link_on_cancel import (
    ExpireLinkOnCancelUseCase,
)
from app.modules.invitations.application.use_cases.request_link_expiry import (
    RequestLinkExpiryUseCase,
)
from app.modules.invitations.domain.interfaces.repositories import (
    InvitationRepository,
    PrivateLinkRepository,
)

logger = logging.getLogger(__name__)

ACCEPT_ON_JOIN_SUBSCRIBER: Final = "invitations.accept_on_join"
REQUEST_EXPIRY_ON_PUBLISHED_SUBSCRIBER: Final = "invitations.request_link_expiry_on_published"
REQUEST_EXPIRY_ON_CHANGED_SUBSCRIBER: Final = "invitations.request_link_expiry_on_changed"
EXPIRE_ON_CANCELLED_SUBSCRIBER: Final = "invitations.expire_link_on_cancelled"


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


def _is_private(payload: object) -> bool:
    return isinstance(payload, dict) and payload.get("type") == "private"


class _RequestExpiryOnPublishedSubscriber(Subscriber):
    """`events.event.published` of a Private Event → request the expiry job at `start_at`. A
    resume carries the same start, so the queueing lock makes it idempotent."""

    name = REQUEST_EXPIRY_ON_PUBLISHED_SUBSCRIBER
    event_name = EVENT_PUBLISHED
    event_version = EVENT_PUBLISHED_VERSION

    def __init__(self, outbox_for: Callable[[AsyncSession], EventOutbox]) -> None:
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        if not _is_private(event.payload):
            return
        await RequestLinkExpiryUseCase(self._outbox_for(session)).execute(
            UUID(str(event.payload["event_id"])),
            datetime.fromisoformat(str(event.payload["start_at"])),
        )


def request_expiry_on_published_subscriber(
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> Subscriber:
    return _RequestExpiryOnPublishedSubscriber(outbox_for)


class _RequestExpiryOnChangedSubscriber(Subscriber):
    """`events.event.changed` of a Private Event whose start changed → request the expiry job at
    the new start (the run for the old start is a no-op at fire time)."""

    name = REQUEST_EXPIRY_ON_CHANGED_SUBSCRIBER
    event_name = EVENT_CHANGED
    event_version = EVENT_CHANGED_VERSION

    def __init__(self, outbox_for: Callable[[AsyncSession], EventOutbox]) -> None:
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        new = payload.get("new")
        if not _is_private(payload) or "start_at" not in payload.get("changed_fields", []):
            return
        if not isinstance(new, dict) or "start_at" not in new:
            return
        await RequestLinkExpiryUseCase(self._outbox_for(session)).execute(
            UUID(str(payload["event_id"])), datetime.fromisoformat(str(new["start_at"]))
        )


def request_expiry_on_changed_subscriber(
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> Subscriber:
    return _RequestExpiryOnChangedSubscriber(outbox_for)


class _ExpireOnCancelledSubscriber(Subscriber):
    name = EXPIRE_ON_CANCELLED_SUBSCRIBER
    event_name = EVENT_CANCELLED
    event_version = EVENT_CANCELLED_VERSION

    def __init__(self, links_for: Callable[[AsyncSession], PrivateLinkRepository]) -> None:
        self._links_for = links_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        await ExpireLinkOnCancelUseCase(self._links_for(session)).execute(
            UUID(str(payload["event_id"])), datetime.fromisoformat(str(payload["cancelled_at"]))
        )


def expire_on_cancelled_subscriber(
    links_for: Callable[[AsyncSession], PrivateLinkRepository],
) -> Subscriber:
    return _ExpireOnCancelledSubscriber(links_for)
