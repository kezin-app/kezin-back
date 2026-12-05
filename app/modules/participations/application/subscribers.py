"""Event subscribers participations declares (`participations.md` §6.2). The composition root
builds them and lists them in `build_subscribers()`. Delivery is deduplicated by the platform
inbox."""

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
)
from app.common.events.envelope import EventEnvelope
from app.common.events.outbox import EventOutbox
from app.common.events.subscriber import Subscriber
from app.modules.participations.application.use_cases.close_cancelled_event import (
    CloseCancelledEventUseCase,
)
from app.modules.participations.application.use_cases.reset_confirmations import (
    ResetConfirmationsUseCase,
)
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository

logger = logging.getLogger(__name__)

RESET_CONFIRMATIONS_SUBSCRIBER: Final = "participations.reset_confirmations_on_changed"
CLOSE_ON_CANCELLED_SUBSCRIBER: Final = "participations.close_on_cancelled"


class _ResetConfirmationsSubscriber(Subscriber):
    """`events.event.changed` with `schedule_or_place_changed` → reset confirmations."""

    name = RESET_CONFIRMATIONS_SUBSCRIBER
    event_name = EVENT_CHANGED
    event_version = EVENT_CHANGED_VERSION

    def __init__(
        self,
        participations_for: Callable[[AsyncSession], ParticipationRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
    ) -> None:
        self._participations_for = participations_for
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        if not payload.get("schedule_or_place_changed"):
            return
        reset = await ResetConfirmationsUseCase(
            self._participations_for(session), self._outbox_for(session)
        ).execute(
            UUID(str(payload["event_id"])), datetime.fromisoformat(str(payload["changed_at"]))
        )
        logger.info(
            "participations_confirmations_reset outbox_id=%s count=%s", event.outbox_id, reset
        )


class _CloseOnCancelledSubscriber(Subscriber):
    """`events.event.cancelled` → expire pending requests and close the Waitlist."""

    name = CLOSE_ON_CANCELLED_SUBSCRIBER
    event_name = EVENT_CANCELLED
    event_version = EVENT_CANCELLED_VERSION

    def __init__(
        self,
        participations_for: Callable[[AsyncSession], ParticipationRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
    ) -> None:
        self._participations_for = participations_for
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        payload = event.payload
        await CloseCancelledEventUseCase(
            self._participations_for(session), self._outbox_for(session)
        ).execute(
            UUID(str(payload["event_id"])), datetime.fromisoformat(str(payload["cancelled_at"]))
        )


def event_terms_subscribers(
    participations_for: Callable[[AsyncSession], ParticipationRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> tuple[Subscriber, ...]:
    return (
        _ResetConfirmationsSubscriber(participations_for, outbox_for),
        _CloseOnCancelledSubscriber(participations_for, outbox_for),
    )
