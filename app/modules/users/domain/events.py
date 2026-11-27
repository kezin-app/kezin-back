"""Events users emits through the platform outbox (`_events.md`); registered in app/core.

`users.user.deleted` v2 is declared so its consumers can subscribe; the users epic emits it
when an account deletion completes (BRQ-02 S5.3).
"""

from datetime import datetime
from typing import Final
from uuid import UUID

from app.common.events.envelope import DomainEvent, EventDefinition
from app.modules.users.domain.entities import AccountStatusChange

USER_DELETED: Final = "users.user.deleted"
USER_DELETED_VERSION: Final = 2
USER_STATUS_CHANGED: Final = "users.user.status_changed"
USER_STATUS_CHANGED_VERSION: Final = 2
USER_MERGED: Final = "users.user.merged"
USER_MERGED_VERSION: Final = 1

USERS_EVENTS: Final = (
    EventDefinition(USER_DELETED, USER_DELETED_VERSION),
    EventDefinition(USER_STATUS_CHANGED, USER_STATUS_CHANGED_VERSION),
    EventDefinition(USER_MERGED, USER_MERGED_VERSION),
)


def user_status_changed_event(change: AccountStatusChange) -> DomainEvent:
    """`users.user.status_changed` v2: the derived account status changed (AD-10)."""
    return DomainEvent(
        name=USER_STATUS_CHANGED,
        version=USER_STATUS_CHANGED_VERSION,
        aggregate_id=change.user_id,
        payload={
            "user_id": change.user_id,
            "status": change.derived.status.value,
            "previous_status": change.previous_status.value,
            "cause": change.cause.value,
            "status_until": change.derived.status_until,
            "reason_code": change.derived.status_reason_code,
            "case_id": change.derived.status_case_id,
            "at": change.at,
        },
    )


def user_merged_event(
    *, user_id: UUID, merged_into_user_id: UUID, merged_at: datetime
) -> DomainEvent:
    """`users.user.merged` v1: a provisional account was closed into another (BRQ-01 A12)."""
    return DomainEvent(
        name=USER_MERGED,
        version=USER_MERGED_VERSION,
        aggregate_id=user_id,
        payload={
            "user_id": user_id,
            "merged_into_user_id": merged_into_user_id,
            "merged_at": merged_at,
        },
    )
