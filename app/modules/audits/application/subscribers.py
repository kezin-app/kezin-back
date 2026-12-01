"""Event subscribers audits declares (`audits.md` §6.2; BRQ-13 R6, A17, AC13). The composition
root builds them with the audit service and lists them in `build_subscribers()`. Delivery is
deduplicated by the platform inbox, so a redelivery writes one entry."""

import logging
from collections.abc import Callable
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.accounts import AccountReader
from app.common.contracts.audit import AuditService
from app.common.contracts.auth_events import (
    STAFF_LOCKED,
    STAFF_LOCKED_VERSION,
    STAFF_SIGNED_IN,
    STAFF_SIGNED_IN_VERSION,
)
from app.common.contracts.reports_events import (
    MODERATION_ACTION_APPLIED,
    MODERATION_ACTION_APPLIED_VERSION,
)
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.audits.application.mappers.audit_event_mapper import (
    parse_staff_locked,
    parse_staff_signed_in,
    parse_system_moderation_action,
)
from app.modules.audits.application.use_cases.record_staff_lockout import (
    RecordStaffLockoutUseCase,
)
from app.modules.audits.application.use_cases.record_staff_sign_in import (
    RecordStaffSignInUseCase,
)
from app.modules.audits.application.use_cases.record_system_moderation_action import (
    RecordSystemModerationActionUseCase,
)

logger = logging.getLogger(__name__)

RECORD_STAFF_SIGN_IN_SUBSCRIBER: Final = "audits.record_staff_sign_in"
RECORD_STAFF_LOCKOUT_SUBSCRIBER: Final = "audits.record_staff_lockout"
RECORD_SYSTEM_MODERATION_ACTION_SUBSCRIBER: Final = "audits.record_system_moderation_action"


class _RecordStaffSignInSubscriber(Subscriber):
    """`auth.staff.signed_in` → action entry; an emergency session also emits
    `audits.emergency_action.recorded`."""

    name = RECORD_STAFF_SIGN_IN_SUBSCRIBER
    event_name = STAFF_SIGNED_IN
    event_version = STAFF_SIGNED_IN_VERSION

    def __init__(
        self,
        audit: AuditService,
        accounts_for: Callable[[AsyncSession], AccountReader],
    ) -> None:
        self._audit = audit
        self._accounts_for = accounts_for

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        signed_in = parse_staff_signed_in(event.outbox_id, event.payload)
        await RecordStaffSignInUseCase(self._audit, self._accounts_for(session)).execute(
            session, signed_in
        )
        logger.info("audits_staff_sign_in_recorded outbox_id=%s", event.outbox_id)


def record_staff_sign_in_subscriber(
    audit: AuditService,
    accounts_for: Callable[[AsyncSession], AccountReader],
) -> Subscriber:
    return _RecordStaffSignInSubscriber(audit, accounts_for)


class _RecordStaffLockoutSubscriber(Subscriber):
    """`auth.staff.locked` → action entry with actor system."""

    name = RECORD_STAFF_LOCKOUT_SUBSCRIBER
    event_name = STAFF_LOCKED
    event_version = STAFF_LOCKED_VERSION

    def __init__(self, audit: AuditService) -> None:
        self._audit = audit

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        locked = parse_staff_locked(event.outbox_id, event.payload)
        await RecordStaffLockoutUseCase(self._audit).execute(session, locked)
        logger.info("audits_staff_lockout_recorded outbox_id=%s", event.outbox_id)


def record_staff_lockout_subscriber(audit: AuditService) -> Subscriber:
    return _RecordStaffLockoutSubscriber(audit)


class _RecordSystemModerationActionSubscriber(Subscriber):
    """`reports.moderation_action.applied` → action entry with actor system; a staff action
    writes nothing (the admin use case logged it synchronously)."""

    name = RECORD_SYSTEM_MODERATION_ACTION_SUBSCRIBER
    event_name = MODERATION_ACTION_APPLIED
    event_version = MODERATION_ACTION_APPLIED_VERSION

    def __init__(self, audit: AuditService) -> None:
        self._audit = audit

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        action = parse_system_moderation_action(event.outbox_id, event.payload)
        if action is None:
            logger.info("audits_moderation_action_ignored outbox_id=%s", event.outbox_id)
            return
        await RecordSystemModerationActionUseCase(self._audit).execute(session, action)
        logger.info("audits_moderation_action_recorded outbox_id=%s", event.outbox_id)


def record_system_moderation_action_subscriber(audit: AuditService) -> Subscriber:
    return _RecordSystemModerationActionSubscriber(audit)
