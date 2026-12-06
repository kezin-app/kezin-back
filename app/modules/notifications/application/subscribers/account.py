"""Account, session and export reactions (story 20-7; `notifications.md` §6.2; BRQ-10 S2, 4.2,
4.7, AC7, AC12; BRQ-01 S8; BRQ-02 A10). Each subscriber calls one use case on the delivery's
session; the platform inbox makes a redelivery a no-op. Every reaction that creates a row goes
through the creation pipeline, which drops erased users (`AccountReader.filter_erased`) and
inactive ones. Payload values arrive as JSON text."""

import logging
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.users_events import (
    EXPORT_EXPIRED,
    EXPORT_EXPIRED_VERSION,
    EXPORT_READY,
    EXPORT_READY_VERSION,
    USER_DELETED,
    USER_DELETED_VERSION,
    USER_DELETION_REQUESTED,
    USER_DELETION_REQUESTED_VERSION,
    USER_MERGED,
    USER_MERGED_VERSION,
)
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.notifications.application.dto import ErasedUserData, NotificationDeps
from app.modules.notifications.application.mappers.account_notice_mapper import (
    deletion_confirmed_draft,
    export_expired_draft,
    export_ready_draft,
    new_sign_in_draft,
    signed_out_elsewhere_draft,
)
from app.modules.notifications.application.use_cases.apply_session_revocation import (
    ApplySessionRevocationUseCase,
)
from app.modules.notifications.application.use_cases.create_account_notice import (
    CreateAccountNoticeUseCase,
)
from app.modules.notifications.application.use_cases.drop_queued_marketing import (
    DropQueuedMarketingUseCase,
)
from app.modules.notifications.application.use_cases.erase_user_notifications import (
    EraseUserNotificationsUseCase,
)
from app.modules.notifications.application.use_cases.notify_new_sign_in import (
    NotifyNewSignInUseCase,
)

logger = logging.getLogger(__name__)

# Events of owners without a shared constant (`_events.md`); the registry checks both at start.
SESSION_CREATED: Final = "auth.session.created"
SESSION_CREATED_VERSION: Final = 1
SESSION_REVOKED: Final = "auth.session.revoked"
SESSION_REVOKED_VERSION: Final = 1
CONSENT_CHANGED: Final = "users.consent.changed"
CONSENT_CHANGED_VERSION: Final = 1

NOTIFY_NEW_SIGN_IN_SUBSCRIBER: Final = "notifications.notify_new_sign_in"
APPLY_SESSION_REVOKED_SUBSCRIBER: Final = "notifications.apply_session_revoked"
NOTIFY_DELETION_CONFIRMED_SUBSCRIBER: Final = "notifications.notify_deletion_confirmed"
ERASE_ON_USER_DELETED_SUBSCRIBER: Final = "notifications.erase_on_user_deleted"
ERASE_ON_USER_MERGED_SUBSCRIBER: Final = "notifications.erase_on_user_merged"
DROP_MARKETING_ON_CONSENT_SUBSCRIBER: Final = "notifications.drop_marketing_on_consent_withdrawn"
NOTIFY_EXPORT_READY_SUBSCRIBER: Final = "notifications.notify_export_ready"
NOTIFY_EXPORT_EXPIRED_SUBSCRIBER: Final = "notifications.notify_export_expired"


def build_account_subscribers(deps: NotificationDeps) -> tuple[Subscriber, ...]:
    return (
        _NewSignInSubscriber(deps),
        _SessionRevokedSubscriber(deps),
        _DeletionConfirmedSubscriber(deps),
        _UserDeletedSubscriber(deps),
        _UserMergedSubscriber(deps),
        _ConsentChangedSubscriber(deps),
        _ExportReadySubscriber(deps),
        _ExportExpiredSubscriber(deps),
    )


def _user_id(event: EventEnvelope) -> UUID:
    return UUID(str(event.payload["user_id"]))


class _AccountSubscriber(Subscriber):
    def __init__(self, deps: NotificationDeps) -> None:
        self._deps = deps

    def _notices(self, session: AsyncSession) -> CreateAccountNoticeUseCase:
        deps = self._deps
        return CreateAccountNoticeUseCase(
            deps.notifications_for(session),
            deps.settings_for(session),
            deps.accounts_for(session),
            deps.blocks_for(session),
            deps.outbox_for(session),
            deps.clock,
        )

    def _eraser(self, session: AsyncSession) -> EraseUserNotificationsUseCase:
        deps = self._deps
        return EraseUserNotificationsUseCase(
            deps.push_tokens_for(session),
            deps.settings_for(session),
            deps.notifications_for(session),
        )

    def _log_created(self, event: EventEnvelope, created: list[UUID]) -> None:
        logger.info(
            "notifications_account_notice subscriber=%s outbox_id=%s created=%s",
            self.name,
            event.outbox_id,
            len(created),
        )


class _NewSignInSubscriber(_AccountSubscriber):
    """`auth.session.created` -> N13 `new_sign_in` (app sessions only)."""

    name = NOTIFY_NEW_SIGN_IN_SUBSCRIBER
    event_name = SESSION_CREATED
    event_version = SESSION_CREATED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        deps = self._deps
        created = await NotifyNewSignInUseCase(
            deps.push_tokens_for(session),
            deps.notifications_for(session),
            deps.settings_for(session),
            deps.accounts_for(session),
            deps.blocks_for(session),
            deps.outbox_for(session),
            deps.clock,
        ).execute(new_sign_in_draft(event.payload, event.outbox_id))
        self._log_created(event, created)


class _SessionRevokedSubscriber(_AccountSubscriber):
    """`auth.session.revoked` -> delete the session's push token; N13 `signed_out_elsewhere`
    for `revoked_by_user`."""

    name = APPLY_SESSION_REVOKED_SUBSCRIBER
    event_name = SESSION_REVOKED
    event_version = SESSION_REVOKED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        deps = self._deps
        deleted = await ApplySessionRevocationUseCase(
            deps.push_tokens_for(session),
            deps.notifications_for(session),
            deps.settings_for(session),
            deps.accounts_for(session),
            deps.blocks_for(session),
            deps.outbox_for(session),
            deps.clock,
        ).execute(
            UUID(str(event.payload["session_id"])),
            signed_out_elsewhere_draft(event.payload, event.outbox_id),
        )
        logger.info(
            "notifications_session_revoked outbox_id=%s reason=%s token_deleted=%s",
            event.outbox_id,
            event.payload["reason"],
            deleted,
        )


class _DeletionConfirmedSubscriber(_AccountSubscriber):
    """`users.user.deletion_requested` -> N13 `deletion_confirmed`."""

    name = NOTIFY_DELETION_CONFIRMED_SUBSCRIBER
    event_name = USER_DELETION_REQUESTED
    event_version = USER_DELETION_REQUESTED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        created = await self._notices(session).execute(
            deletion_confirmed_draft(event.payload, event.outbox_id)
        )
        self._log_created(event, created)


class _UserDeletedSubscriber(_AccountSubscriber):
    """`users.user.deleted` v2 -> delete tokens, settings, items and N15 schedules. No
    `held_scopes` entry names notifications (no legal hold covers its rows), so the scopes are
    not read (D-NTF-7-7)."""

    name = ERASE_ON_USER_DELETED_SUBSCRIBER
    event_name = USER_DELETED
    event_version = USER_DELETED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        user_id = _user_id(event)
        erased = await self._eraser(session).execute(user_id, with_check_off_schedules=True)
        _log_erased(self.name, user_id, event, erased)


class _UserMergedSubscriber(_AccountSubscriber):
    """`users.user.merged` -> delete the provisional account's tokens, settings and items."""

    name = ERASE_ON_USER_MERGED_SUBSCRIBER
    event_name = USER_MERGED
    event_version = USER_MERGED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        user_id = _user_id(event)
        erased = await self._eraser(session).execute(user_id, with_check_off_schedules=False)
        _log_erased(self.name, user_id, event, erased)


class _ConsentChangedSubscriber(_AccountSubscriber):
    """`users.consent.changed` -> a C5 withdrawal drops the queued marketing items."""

    name = DROP_MARKETING_ON_CONSENT_SUBSCRIBER
    event_name = CONSENT_CHANGED
    event_version = CONSENT_CHANGED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        dropped = await DropQueuedMarketingUseCase(
            self._deps.notifications_for(session), self._deps.deliveries_for(session)
        ).execute(
            _user_id(event),
            str(event.payload["consent_type"]),
            bool(event.payload["granted"]),
        )
        if dropped:
            logger.info(
                "notifications_marketing_dropped outbox_id=%s dropped=%s",
                event.outbox_id,
                dropped,
            )


class _ExportReadySubscriber(_AccountSubscriber):
    """`users.export.ready` -> N14 `ready`."""

    name = NOTIFY_EXPORT_READY_SUBSCRIBER
    event_name = EXPORT_READY
    event_version = EXPORT_READY_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        created = await self._notices(session).execute(
            export_ready_draft(event.payload, event.outbox_id)
        )
        self._log_created(event, created)


class _ExportExpiredSubscriber(_AccountSubscriber):
    """`users.export.expired` -> N14 `expired`."""

    name = NOTIFY_EXPORT_EXPIRED_SUBSCRIBER
    event_name = EXPORT_EXPIRED
    event_version = EXPORT_EXPIRED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        created = await self._notices(session).execute(
            export_expired_draft(event.payload, event.outbox_id)
        )
        self._log_created(event, created)


def _log_erased(name: str, user_id: UUID, event: EventEnvelope, erased: ErasedUserData) -> None:
    logger.info(
        "notifications_user_data_erased subscriber=%s user_id=%s outbox_id=%s erased=%s",
        name,
        user_id,
        event.outbox_id,
        erased,
    )
