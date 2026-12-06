"""Staff web-push token reactions (story 20-14; `notifications.md` §6.2; BRQ-13 A2, R11;
Decision D-35). Each subscriber calls one use case on the delivery's session; the platform inbox
makes a redelivery a no-op. Payload values arrive as JSON text."""

from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.users_events import USER_DELETED, USER_DELETED_VERSION
from app.common.events.envelope import EventEnvelope
from app.common.events.subscriber import Subscriber
from app.modules.notifications.application.dto import NotificationDeps
from app.modules.notifications.application.use_cases.remove_deleted_user_staff_push_tokens import (
    RemoveDeletedUserStaffPushTokensUseCase,
)
from app.modules.notifications.application.use_cases.remove_revoked_session_staff_push_token import (
    RemoveRevokedSessionStaffPushTokenUseCase,
)

# Declared by auth (`_events.md`); the registry checks name and version at start.
SESSION_REVOKED: Final = "auth.session.revoked"
SESSION_REVOKED_VERSION: Final = 1

REMOVE_STAFF_TOKEN_ON_SESSION_REVOKED_SUBSCRIBER: Final = (
    "notifications.remove_staff_push_token_on_session_revoked"
)
REMOVE_STAFF_TOKENS_ON_USER_DELETED_SUBSCRIBER: Final = (
    "notifications.remove_staff_push_tokens_on_user_deleted"
)


def build_staff_push_subscribers(deps: NotificationDeps) -> tuple[Subscriber, ...]:
    return (_SessionRevokedSubscriber(deps), _UserDeletedSubscriber(deps))


class _SessionRevokedSubscriber(Subscriber):
    """`auth.session.revoked` -> the session's staff token goes, except for `idle_timeout`."""

    name = REMOVE_STAFF_TOKEN_ON_SESSION_REVOKED_SUBSCRIBER
    event_name = SESSION_REVOKED
    event_version = SESSION_REVOKED_VERSION

    def __init__(self, deps: NotificationDeps) -> None:
        self._deps = deps

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await RemoveRevokedSessionStaffPushTokenUseCase(
            self._deps.staff_push_tokens_for(session)
        ).execute(UUID(str(event.payload["session_id"])), str(event.payload["reason"]))


class _UserDeletedSubscriber(Subscriber):
    """`users.user.deleted` -> every staff token of the account goes."""

    name = REMOVE_STAFF_TOKENS_ON_USER_DELETED_SUBSCRIBER
    event_name = USER_DELETED
    event_version = USER_DELETED_VERSION

    def __init__(self, deps: NotificationDeps) -> None:
        self._deps = deps

    async def handle(self, event: EventEnvelope, session: AsyncSession) -> None:
        await RemoveDeletedUserStaffPushTokensUseCase(
            self._deps.staff_push_tokens_for(session)
        ).execute(UUID(str(event.payload["user_id"])))
