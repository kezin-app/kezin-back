"""Event subscribers media declares (media.md §6.2). The composition root builds them with their
repositories and lists them in `build_subscribers()`."""

import logging
from collections.abc import Callable
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.reports_events import (
    CASE_PURGED,
    CASE_PURGED_VERSION,
    MODERATION_ACTION_APPLIED,
    MODERATION_ACTION_APPLIED_VERSION,
    MODERATION_ACTION_FINALIZED,
    MODERATION_ACTION_FINALIZED_VERSION,
    MODERATION_ACTION_REVERTED,
    MODERATION_ACTION_REVERTED_VERSION,
)
from app.common.contracts.users_events import LEGAL_HOLD_RELEASED, LEGAL_HOLD_RELEASED_VERSION
from app.common.events.envelope import EventEnvelope
from app.common.events.outbox import EventOutbox
from app.common.events.subscriber import Subscriber
from app.modules.media.application.mappers.moderation_event_mapper import (
    parse_finalize,
    parse_hide,
    parse_purged_media_ids,
    parse_restore,
)
from app.modules.media.application.mappers.user_event_mapper import (
    parse_legal_hold_released,
    parse_user_deleted,
)
from app.modules.media.application.use_cases.erase_user_media import EraseUserMediaUseCase
from app.modules.media.application.use_cases.hide_media import HideMediaUseCase
from app.modules.media.application.use_cases.release_case_media import ReleaseCaseMediaUseCase
from app.modules.media.application.use_cases.release_media_hold import ReleaseMediaHoldUseCase
from app.modules.media.application.use_cases.remove_media import RemoveMediaUseCase
from app.modules.media.application.use_cases.restore_media import RestoreMediaUseCase
from app.modules.media.domain.interfaces.integrations import MediaFileStorageSource
from app.modules.media.domain.interfaces.repositories import (
    MediaAttachmentRepository,
    MediaObjectRepository,
)

logger = logging.getLogger(__name__)

HIDE_ON_MODERATION_SUBSCRIBER: Final = "media.hide_on_moderation"
RESTORE_ON_REVERT_SUBSCRIBER: Final = "media.restore_on_revert"
REMOVE_ON_FINALIZE_SUBSCRIBER: Final = "media.remove_on_finalize"
RELEASE_CASE_MEDIA_SUBSCRIBER: Final = "media.release_case_media"
ERASE_USER_MEDIA_SUBSCRIBER: Final = "media.erase_user_media"
PURGE_RELEASED_HOLD_SUBSCRIBER: Final = "media.purge_released_hold"
USER_DELETED_EVENT: Final = "users.user.deleted"
USER_DELETED_VERSION: Final = 2


class _HideOnModerationSubscriber(Subscriber):
    """`reports.moderation_action.applied` → hide the image (BRQ-11 A12; adversary F11)."""

    name = HIDE_ON_MODERATION_SUBSCRIBER
    event_name = MODERATION_ACTION_APPLIED
    event_version = MODERATION_ACTION_APPLIED_VERSION

    def __init__(
        self,
        media_for: Callable[[AsyncSession], MediaObjectRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
    ) -> None:
        self._media_for = media_for
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        command = parse_hide(event.payload)
        if command is None:
            logger.info("media_moderation_ignored outbox_id=%s", event.outbox_id)
            return
        hidden = await HideMediaUseCase(
            self._media_for(session), self._outbox_for(session)
        ).execute(command)
        logger.info("media_hide_handled outbox_id=%s hidden=%s", event.outbox_id, hidden)


class _RestoreOnRevertSubscriber(Subscriber):
    """`reports.moderation_action.reverted` → the image is visible again (BRQ-11 A12)."""

    name = RESTORE_ON_REVERT_SUBSCRIBER
    event_name = MODERATION_ACTION_REVERTED
    event_version = MODERATION_ACTION_REVERTED_VERSION

    def __init__(
        self,
        media_for: Callable[[AsyncSession], MediaObjectRepository],
        outbox_for: Callable[[AsyncSession], EventOutbox],
    ) -> None:
        self._media_for = media_for
        self._outbox_for = outbox_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        command = parse_restore(event.payload)
        if command is None:
            logger.info("media_moderation_ignored outbox_id=%s", event.outbox_id)
            return
        restored = await RestoreMediaUseCase(
            self._media_for(session), self._outbox_for(session)
        ).execute(command)
        logger.info("media_restore_handled outbox_id=%s restored=%s", event.outbox_id, restored)


class _RemoveOnFinalizeSubscriber(Subscriber):
    """`reports.moderation_action.finalized` → the hidden image is removed (BRQ-11 R10)."""

    name = REMOVE_ON_FINALIZE_SUBSCRIBER
    event_name = MODERATION_ACTION_FINALIZED
    event_version = MODERATION_ACTION_FINALIZED_VERSION

    def __init__(self, media_for: Callable[[AsyncSession], MediaObjectRepository]) -> None:
        self._media_for = media_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        command = parse_finalize(event.payload)
        if command is None:
            logger.info("media_moderation_ignored outbox_id=%s", event.outbox_id)
            return
        removed = await RemoveMediaUseCase(self._media_for(session)).execute(command)
        logger.info("media_remove_handled outbox_id=%s removed=%s", event.outbox_id, removed)


class _ReleaseCaseMediaSubscriber(Subscriber):
    """`reports.case.purged` → release the retained evidence and snapshot images (BRQ-11 R9)."""

    name = RELEASE_CASE_MEDIA_SUBSCRIBER
    event_name = CASE_PURGED
    event_version = CASE_PURGED_VERSION

    def __init__(
        self, attachments_for: Callable[[AsyncSession], MediaAttachmentRepository]
    ) -> None:
        self._attachments_for = attachments_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        media_ids = parse_purged_media_ids(event.payload)
        changed = await ReleaseCaseMediaUseCase(self._attachments_for(session)).execute(media_ids)
        logger.info(
            "media_case_purge_handled outbox_id=%s requested=%s retention_cleared=%s",
            event.outbox_id,
            len(media_ids),
            changed,
        )


class _EraseUserMediaSubscriber(Subscriber):
    """`users.user.deleted` v2 → release and purge the user's images, except held ones
    (BRQ-02 S5.3, A8; adversary F9)."""

    name = ERASE_USER_MEDIA_SUBSCRIBER
    event_name = USER_DELETED_EVENT
    event_version = USER_DELETED_VERSION

    def __init__(
        self,
        media_for: Callable[[AsyncSession], MediaObjectRepository],
        attachments_for: Callable[[AsyncSession], MediaAttachmentRepository],
        files: MediaFileStorageSource,
    ) -> None:
        self._media_for = media_for
        self._attachments_for = attachments_for
        self._files = files

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        command = parse_user_deleted(event.payload)
        async with self._files.open() as files:
            discarded = await EraseUserMediaUseCase(
                self._media_for(session), self._attachments_for(session), files
            ).execute(command)
        logger.info("media_erasure_handled outbox_id=%s discarded=%s", event.outbox_id, discarded)


class _PurgeReleasedHoldSubscriber(Subscriber):
    """`users.legal_hold.released` (module media) → erase the released images (adversary F9)."""

    name = PURGE_RELEASED_HOLD_SUBSCRIBER
    event_name = LEGAL_HOLD_RELEASED
    event_version = LEGAL_HOLD_RELEASED_VERSION

    def __init__(
        self,
        media_for: Callable[[AsyncSession], MediaObjectRepository],
        attachments_for: Callable[[AsyncSession], MediaAttachmentRepository],
        files: MediaFileStorageSource,
    ) -> None:
        self._media_for = media_for
        self._attachments_for = attachments_for
        self._files = files

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        command = parse_legal_hold_released(event.payload)
        if command is None:
            logger.info("media_hold_ignored outbox_id=%s", event.outbox_id)
            return
        async with self._files.open() as files:
            discarded = await ReleaseMediaHoldUseCase(
                self._media_for(session), self._attachments_for(session), files
            ).execute(command)
        logger.info("media_hold_released outbox_id=%s discarded=%s", event.outbox_id, discarded)


def erase_user_media_subscriber(
    media_for: Callable[[AsyncSession], MediaObjectRepository],
    attachments_for: Callable[[AsyncSession], MediaAttachmentRepository],
    files: MediaFileStorageSource,
) -> Subscriber:
    return _EraseUserMediaSubscriber(media_for, attachments_for, files)


def purge_released_hold_subscriber(
    media_for: Callable[[AsyncSession], MediaObjectRepository],
    attachments_for: Callable[[AsyncSession], MediaAttachmentRepository],
    files: MediaFileStorageSource,
) -> Subscriber:
    return _PurgeReleasedHoldSubscriber(media_for, attachments_for, files)


def hide_on_moderation_subscriber(
    media_for: Callable[[AsyncSession], MediaObjectRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> Subscriber:
    return _HideOnModerationSubscriber(media_for, outbox_for)


def restore_on_revert_subscriber(
    media_for: Callable[[AsyncSession], MediaObjectRepository],
    outbox_for: Callable[[AsyncSession], EventOutbox],
) -> Subscriber:
    return _RestoreOnRevertSubscriber(media_for, outbox_for)


def remove_on_finalize_subscriber(
    media_for: Callable[[AsyncSession], MediaObjectRepository],
) -> Subscriber:
    return _RemoveOnFinalizeSubscriber(media_for)


def release_case_media_subscriber(
    attachments_for: Callable[[AsyncSession], MediaAttachmentRepository],
) -> Subscriber:
    return _ReleaseCaseMediaSubscriber(attachments_for)
