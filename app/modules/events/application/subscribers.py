"""Event subscribers events declares (events.md §6.2). The composition root builds them with
their repositories and lists them in `build_subscribers()`."""

import logging
from collections.abc import Callable
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.media_events import (
    MEDIA_HIDDEN,
    MEDIA_HIDDEN_VERSION,
    MEDIA_REJECTED,
    MEDIA_REJECTED_VERSION,
)
from app.common.contracts.participation_terms import ParticipationTermsService
from app.common.contracts.participations_events import (
    PARTICIPATION_ENDED,
    PARTICIPATION_ENDED_VERSION,
)
from app.common.contracts.place_catalog import PlaceCatalogReader
from app.common.contracts.places_events import PLACE_UPDATED, PLACE_UPDATED_VERSION
from app.common.contracts.reports_events import (
    MODERATION_ACTION_APPLIED,
    MODERATION_ACTION_APPLIED_VERSION,
    MODERATION_ACTION_REVERTED,
    MODERATION_ACTION_REVERTED_VERSION,
)
from app.common.contracts.users_events import (
    USER_DELETION_REQUESTED,
    USER_DELETION_REQUESTED_VERSION,
    USER_STATUS_CHANGED,
    USER_STATUS_CHANGED_VERSION,
)
from app.common.events.envelope import EventEnvelope
from app.common.events.outbox import EventOutbox
from app.common.events.subscriber import Subscriber
from app.modules.events.application.mappers.consumed_event_mapper import (
    parse_deletion_requested,
    parse_media_hidden,
    parse_media_rejected,
    parse_participation_ended,
    parse_place_updated,
    parse_status_changed,
)
from app.modules.events.application.mappers.moderation_event_mapper import (
    parse_applied,
    parse_reverted,
)
from app.modules.events.application.use_cases.apply_moderation_action import (
    ApplyModerationActionUseCase,
)
from app.modules.events.application.use_cases.apply_owner_status import ApplyOwnerStatusUseCase
from app.modules.events.application.use_cases.cancel_events_of_deleted_user import (
    CancelEventsOfDeletedUserUseCase,
)
from app.modules.events.application.use_cases.count_leave_after_change import (
    CountLeaveAfterChangeUseCase,
)
from app.modules.events.application.use_cases.recheck_place_hours import (
    RecheckPlaceHoursUseCase,
)
from app.modules.events.application.use_cases.remove_event_photo import RemoveEventPhotoUseCase
from app.modules.events.application.use_cases.revert_moderation_action import (
    RevertModerationActionUseCase,
)
from app.modules.events.domain.interfaces.repositories import EventLifecycleRepository

logger = logging.getLogger(__name__)

APPLY_MODERATION_ACTION_SUBSCRIBER: Final = "events.apply_moderation_action"
REVERT_MODERATION_ACTION_SUBSCRIBER: Final = "events.revert_moderation_action"
APPLY_OWNER_STATUS_SUBSCRIBER: Final = "events.apply_owner_status"
CANCEL_EVENTS_OF_DELETED_USER_SUBSCRIBER: Final = "events.cancel_events_of_deleted_user"
COUNT_LEAVE_AFTER_CHANGE_SUBSCRIBER: Final = "events.count_leave_after_change"
APPLY_MEDIA_REJECTED_SUBSCRIBER: Final = "events.apply_media_rejected"
APPLY_MEDIA_HIDDEN_SUBSCRIBER: Final = "events.apply_media_hidden"
RECHECK_PLACE_HOURS_SUBSCRIBER: Final = "events.recheck_place_hours"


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


class _ApplyOwnerStatusSubscriber(Subscriber):
    """`users.user.status_changed`: unpublish on a suspension or a ban, resume after a reverted
    moderation (`_lifecycle.md` T13; BRQ-13 A6, A7, A10)."""

    name = APPLY_OWNER_STATUS_SUBSCRIBER
    event_name = USER_STATUS_CHANGED
    event_version = USER_STATUS_CHANGED_VERSION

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
        changed = await ApplyOwnerStatusUseCase(
            self._events_for(session), self._terms, self._outbox_for(session), session
        ).execute(parse_status_changed(event.payload))
        logger.info("events_owner_status_handled outbox_id=%s changed=%s", event.outbox_id, changed)


class _CancelEventsOfDeletedUserSubscriber(Subscriber):
    """`users.user.deletion_requested`: cancel the user's future events (BRQ-02 S5.1, AC8)."""

    name = CANCEL_EVENTS_OF_DELETED_USER_SUBSCRIBER
    event_name = USER_DELETION_REQUESTED
    event_version = USER_DELETION_REQUESTED_VERSION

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
        cancelled = await CancelEventsOfDeletedUserUseCase(
            self._events_for(session), self._terms, self._outbox_for(session), session
        ).execute(parse_deletion_requested(event.payload))
        logger.info(
            "events_deleted_user_handled outbox_id=%s cancelled=%s", event.outbox_id, cancelled
        )


class _CountLeaveAfterChangeSubscriber(Subscriber):
    """`participations.participation.ended`: leaves after a material change (BRQ-04 A8)."""

    name = COUNT_LEAVE_AFTER_CHANGE_SUBSCRIBER
    event_name = PARTICIPATION_ENDED
    event_version = PARTICIPATION_ENDED_VERSION

    def __init__(self, events_for: Callable[[AsyncSession], EventLifecycleRepository]) -> None:
        self._events_for = events_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        counted = await CountLeaveAfterChangeUseCase(self._events_for(session)).execute(
            parse_participation_ended(event.payload)
        )
        logger.info("events_leave_counted outbox_id=%s counted=%s", event.outbox_id, counted)


class _ApplyMediaRejectedSubscriber(Subscriber):
    """`media.media.rejected` of an event photo: drop the row and tell the organizer
    (BRQ-04 A17)."""

    name = APPLY_MEDIA_REJECTED_SUBSCRIBER
    event_name = MEDIA_REJECTED
    event_version = MEDIA_REJECTED_VERSION

    def __init__(
        self,
        events_for: Callable[[AsyncSession], EventLifecycleRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
    ) -> None:
        self._events_for = events_for
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        removed = await RemoveEventPhotoUseCase(
            self._events_for(session), self._outbox_for(session)
        ).execute(parse_media_rejected(event.payload), delete_row=True)
        logger.info("events_photo_rejected outbox_id=%s removed=%s", event.outbox_id, removed)


class _ApplyMediaHiddenSubscriber(Subscriber):
    """`media.media.hidden` of an event photo: keep the row, tell the organizer (adversary
    F11; BRQ-04 A17)."""

    name = APPLY_MEDIA_HIDDEN_SUBSCRIBER
    event_name = MEDIA_HIDDEN
    event_version = MEDIA_HIDDEN_VERSION

    def __init__(
        self,
        events_for: Callable[[AsyncSession], EventLifecycleRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
    ) -> None:
        self._events_for = events_for
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        removed = await RemoveEventPhotoUseCase(
            self._events_for(session), self._outbox_for(session)
        ).execute(parse_media_hidden(event.payload), delete_row=False)
        logger.info("events_photo_hidden outbox_id=%s removed=%s", event.outbox_id, removed)


class _RecheckPlaceHoursSubscriber(Subscriber):
    """`places.place.updated`: re-check upcoming events against new hours (BRQ-04 A20)."""

    name = RECHECK_PLACE_HOURS_SUBSCRIBER
    event_name = PLACE_UPDATED
    event_version = PLACE_UPDATED_VERSION

    def __init__(
        self,
        events_for: Callable[[AsyncSession], EventLifecycleRepository],
        places_for: Callable[[AsyncSession], PlaceCatalogReader],
        outbox_for: Callable[[AsyncSession], EventOutbox],
    ) -> None:
        self._events_for = events_for
        self._places_for = places_for
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        conflicts = await RecheckPlaceHoursUseCase(
            self._events_for(session), self._places_for(session), self._outbox_for(session)
        ).execute(parse_place_updated(event.payload))
        logger.info(
            "events_place_hours_rechecked outbox_id=%s conflicts=%s", event.outbox_id, conflicts
        )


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


def apply_owner_status_subscriber(
    events_for: Callable[[AsyncSession], EventLifecycleRepository],
    terms: ParticipationTermsService,
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> Subscriber:
    return _ApplyOwnerStatusSubscriber(events_for, terms, outbox_for)


def cancel_events_of_deleted_user_subscriber(
    events_for: Callable[[AsyncSession], EventLifecycleRepository],
    terms: ParticipationTermsService,
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> Subscriber:
    return _CancelEventsOfDeletedUserSubscriber(events_for, terms, outbox_for)


def count_leave_after_change_subscriber(
    events_for: Callable[[AsyncSession], EventLifecycleRepository],
) -> Subscriber:
    return _CountLeaveAfterChangeSubscriber(events_for)


def apply_media_rejected_subscriber(
    events_for: Callable[[AsyncSession], EventLifecycleRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> Subscriber:
    return _ApplyMediaRejectedSubscriber(events_for, outbox_for)


def apply_media_hidden_subscriber(
    events_for: Callable[[AsyncSession], EventLifecycleRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> Subscriber:
    return _ApplyMediaHiddenSubscriber(events_for, outbox_for)


def recheck_place_hours_subscriber(
    events_for: Callable[[AsyncSession], EventLifecycleRepository],
    places_for: Callable[[AsyncSession], PlaceCatalogReader],
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> Subscriber:
    return _RecheckPlaceHoursSubscriber(events_for, places_for, outbox_for)
