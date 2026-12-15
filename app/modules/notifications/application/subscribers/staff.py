"""Staff alert reactions (story 20-12; `notifications.md` §6.2; BRQ-13 S5, A17, AC13; BRQ-01
A14; Decision D-20). Each subscriber calls one use case on the delivery's session; the platform
inbox makes a redelivery a no-op. Payload values arrive as JSON text."""

import logging
from collections.abc import Mapping
from typing import Any, Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.auth_events import STAFF_LOCKED, STAFF_LOCKED_VERSION
from app.common.contracts.incidents_events import (
    INCIDENT_REGISTERED,
    INCIDENT_REGISTERED_VERSION,
)
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.notifications.application.dto import NotificationDeps
from app.modules.notifications.application.use_cases.alert_emergency_activity import (
    AlertEmergencyActivityUseCase,
)
from app.modules.notifications.application.use_cases.send_staff_alert import (
    SendStaffAlertUseCase,
)
from app.modules.notifications.domain.enums import StaffAlertType
from app.modules.notifications.domain.rules.params import INCIDENT_NUMBER, LOCKED_UNTIL
from app.modules.notifications.domain.rules.staff_alerts import (
    ADMIN_ROLES,
    AGE_REVIEW_ROLES,
    INCIDENT_OBJECT_TYPE,
    STAFF_ACCOUNT_OBJECT_TYPE,
)

logger = logging.getLogger(__name__)

# Events of owners without a shared constant (`_events.md`); the registry checks both at start.
AGE_REVIEW_QUEUED: Final = "users.age_review.queued"
AGE_REVIEW_QUEUED_VERSION: Final = 1
EMERGENCY_ACTION_RECORDED: Final = "audits.emergency_action.recorded"
EMERGENCY_ACTION_RECORDED_VERSION: Final = 1

ALERT_STAFF_LOCKED_SUBSCRIBER: Final = "notifications.alert_staff_locked"
ALERT_AGE_REVIEW_QUEUED_SUBSCRIBER: Final = "notifications.alert_age_review_queued"
ALERT_INCIDENT_REGISTERED_SUBSCRIBER: Final = "notifications.alert_incident_registered"
ALERT_EMERGENCY_ACTIVITY_SUBSCRIBER: Final = "notifications.alert_emergency_activity"


def build_staff_subscribers(deps: NotificationDeps) -> tuple[Subscriber, ...]:
    return (
        _StaffLockedSubscriber(deps),
        _AgeReviewQueuedSubscriber(deps),
        _IncidentRegisteredSubscriber(deps),
        _EmergencyActivitySubscriber(deps),
    )


def _uuid(payload: Mapping[str, Any], key: str) -> UUID:
    return UUID(str(payload[key]))


def _optional_uuid(payload: Mapping[str, Any], key: str) -> UUID | None:
    value = payload.get(key)
    return None if value is None else UUID(str(value))


class _RoleAlertSubscriber(Subscriber):
    def __init__(self, deps: NotificationDeps) -> None:
        self._deps = deps

    def _use_case(self, session: AsyncSession) -> SendStaffAlertUseCase:
        return SendStaffAlertUseCase(
            self._deps.staff_alerts_for(session), self._deps.outbox_for(session), self._deps.clock
        )


class _StaffLockedSubscriber(_RoleAlertSubscriber):
    """`auth.staff.locked` -> `staff_account_locked` to admins. The alert keeps no object id, so
    a later lockout of the same account is a new alert (D-NTF-12-3)."""

    name = ALERT_STAFF_LOCKED_SUBSCRIBER
    event_name = STAFF_LOCKED
    event_version = STAFF_LOCKED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await self._use_case(session).execute(
            StaffAlertType.STAFF_ACCOUNT_LOCKED,
            ADMIN_ROLES,
            STAFF_ACCOUNT_OBJECT_TYPE,
            None,
            {LOCKED_UNTIL: str(event.payload["locked_until"])},
        )


class _AgeReviewQueuedSubscriber(_RoleAlertSubscriber):
    """`users.age_review.queued` -> `age_review_queued` to super admins, admins and moderators,
    keyed by the review."""

    name = ALERT_AGE_REVIEW_QUEUED_SUBSCRIBER
    event_name = AGE_REVIEW_QUEUED
    event_version = AGE_REVIEW_QUEUED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await self._use_case(session).execute(
            StaffAlertType.AGE_REVIEW_QUEUED,
            AGE_REVIEW_ROLES,
            None,
            _uuid(event.payload, "review_id"),
            {},
        )


class _IncidentRegisteredSubscriber(_RoleAlertSubscriber):
    """`incidents.incident.registered` -> `incident_registered` to admins (SPEC N-3)."""

    name = ALERT_INCIDENT_REGISTERED_SUBSCRIBER
    event_name = INCIDENT_REGISTERED
    event_version = INCIDENT_REGISTERED_VERSION

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await self._use_case(session).execute(
            StaffAlertType.INCIDENT_REGISTERED,
            ADMIN_ROLES,
            INCIDENT_OBJECT_TYPE,
            _uuid(event.payload, "incident_id"),
            {INCIDENT_NUMBER: str(event.payload["incident_number"])},
        )


class _EmergencyActivitySubscriber(Subscriber):
    """`audits.emergency_action.recorded` -> `emergency_admin_activity` to every other
    non-emergency super admin (BRQ-13 A17, AC13; SPEC N-6)."""

    name = ALERT_EMERGENCY_ACTIVITY_SUBSCRIBER
    event_name = EMERGENCY_ACTION_RECORDED
    event_version = EMERGENCY_ACTION_RECORDED_VERSION

    def __init__(self, deps: NotificationDeps) -> None:
        self._deps = deps

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        deps = self._deps
        await AlertEmergencyActivityUseCase(
            deps.staff_alerts_for(session),
            deps.outbox_for(session),
            deps.accounts_for(session),
            deps.staff_credentials_for(session),
            deps.clock,
        ).execute(_uuid(event.payload, "entry_id"), _optional_uuid(event.payload, "actor_id"))
