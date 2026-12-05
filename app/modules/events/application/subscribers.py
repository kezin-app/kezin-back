"""Event subscribers events declares (events.md §6.2). The composition root builds them with
their repositories and lists them in `build_subscribers()`."""

import logging
from collections.abc import Callable
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.participation_terms import ParticipationTermsService
from app.common.contracts.reports_events import (
    MODERATION_ACTION_APPLIED,
    MODERATION_ACTION_APPLIED_VERSION,
    MODERATION_ACTION_REVERTED,
    MODERATION_ACTION_REVERTED_VERSION,
)
from app.common.events.envelope import EventEnvelope
from app.common.events.outbox import EventOutbox
from app.common.events.subscriber import Subscriber
from app.modules.events.application.mappers.moderation_event_mapper import (
    parse_applied,
    parse_reverted,
)
from app.modules.events.application.use_cases.apply_moderation_action import (
    ApplyModerationActionUseCase,
)
from app.modules.events.application.use_cases.revert_moderation_action import (
    RevertModerationActionUseCase,
)
from app.modules.events.domain.interfaces.repositories import EventLifecycleRepository

logger = logging.getLogger(__name__)

APPLY_MODERATION_ACTION_SUBSCRIBER: Final = "events.apply_moderation_action"
REVERT_MODERATION_ACTION_SUBSCRIBER: Final = "events.revert_moderation_action"


class _ApplyModerationActionSubscriber(Subscriber):
    """`reports.moderation_action.applied` on an event: approve, decline, unpublish, cancel,
    hide or remove it, only while its state and review round still match (BRQ-04 S4, A11)."""

    name = APPLY_MODERATION_ACTION_SUBSCRIBER
    event_name = MODERATION_ACTION_APPLIED
    event_version = MODERATION_ACTION_APPLIED_VERSION

    def __init__(
        self,
        events_for: Callable[[AsyncSession], EventLifecycleRepository],
        terms: ParticipationTermsService,
        outbox_for: Callable[[AsyncSession], EventOutbox],
    ) -> None:
        self._events_for = events_for
        self._terms = terms
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        command = parse_applied(event.payload)
        if command is None:
            logger.info("events_moderation_ignored outbox_id=%s", event.outbox_id)
            return
        applied = await ApplyModerationActionUseCase(
            self._events_for(session), self._terms, self._outbox_for(session), session
        ).execute(command)
        logger.info("events_moderation_handled outbox_id=%s applied=%s", event.outbox_id, applied)


class _RevertModerationActionSubscriber(Subscriber):
    """`reports.moderation_action.reverted` on an event: it resumes unless it was cancelled
    (BRQ-13 A10)."""

    name = REVERT_MODERATION_ACTION_SUBSCRIBER
    event_name = MODERATION_ACTION_REVERTED
    event_version = MODERATION_ACTION_REVERTED_VERSION

    def __init__(
        self,
        events_for: Callable[[AsyncSession], EventLifecycleRepository],
        terms: ParticipationTermsService,
        outbox_for: Callable[[AsyncSession], EventOutbox],
    ) -> None:
        self._events_for = events_for
        self._terms = terms
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        command = parse_reverted(event.payload)
        if command is None:
            logger.info("events_moderation_ignored outbox_id=%s", event.outbox_id)
            return
        resumed = await RevertModerationActionUseCase(
            self._events_for(session), self._terms, self._outbox_for(session), session
        ).execute(command)
        logger.info("events_moderation_reverted outbox_id=%s resumed=%s", event.outbox_id, resumed)


def apply_moderation_action_subscriber(
    events_for: Callable[[AsyncSession], EventLifecycleRepository],
    terms: ParticipationTermsService,
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> Subscriber:
    return _ApplyModerationActionSubscriber(events_for, terms, outbox_for)


def revert_moderation_action_subscriber(
    events_for: Callable[[AsyncSession], EventLifecycleRepository],
    terms: ParticipationTermsService,
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> Subscriber:
    return _RevertModerationActionSubscriber(events_for, terms, outbox_for)
