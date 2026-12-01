"""Events users emits through the platform outbox (`_events.md`); registered in app/core."""

from collections.abc import Sequence
from datetime import datetime
from typing import Final
from uuid import UUID

from app.common.contracts.users_events import LEGAL_HOLD_RELEASED, LEGAL_HOLD_RELEASED_VERSION
from app.common.events.envelope import DomainEvent, EventDefinition
from app.modules.users.domain.entities import (
    AccountStatusChange,
    AgeReview,
    CommercialChange,
    ConsentRecord,
    DataExport,
    DeletionRequested,
    HeldScope,
)

USER_DELETED: Final = "users.user.deleted"
USER_DELETED_VERSION: Final = 2
USER_STATUS_CHANGED: Final = "users.user.status_changed"
USER_STATUS_CHANGED_VERSION: Final = 2
USER_MERGED: Final = "users.user.merged"
USER_MERGED_VERSION: Final = 1
USER_REGISTERED: Final = "users.user.registered"
USER_REGISTERED_VERSION: Final = 1
CONSENT_CHANGED: Final = "users.consent.changed"
CONSENT_CHANGED_VERSION: Final = 1
AGE_REVIEW_QUEUED: Final = "users.age_review.queued"
AGE_REVIEW_QUEUED_VERSION: Final = 1
USER_COMMERCIAL_CHANGED: Final = "users.user.commercial_changed"
USER_COMMERCIAL_CHANGED_VERSION: Final = 1
USER_DELETION_REQUESTED: Final = "users.user.deletion_requested"
USER_DELETION_REQUESTED_VERSION: Final = 1
EXPORT_REQUESTED: Final = "users.export.requested"
EXPORT_REQUESTED_VERSION: Final = 1
EXPORT_READY: Final = "users.export.ready"
EXPORT_READY_VERSION: Final = 1
EXPORT_EXPIRED: Final = "users.export.expired"
EXPORT_EXPIRED_VERSION: Final = 1

USERS_EVENTS: Final = (
    EventDefinition(USER_DELETED, USER_DELETED_VERSION),
    EventDefinition(USER_STATUS_CHANGED, USER_STATUS_CHANGED_VERSION),
    EventDefinition(USER_MERGED, USER_MERGED_VERSION),
    EventDefinition(USER_REGISTERED, USER_REGISTERED_VERSION),
    EventDefinition(CONSENT_CHANGED, CONSENT_CHANGED_VERSION),
    EventDefinition(AGE_REVIEW_QUEUED, AGE_REVIEW_QUEUED_VERSION),
    EventDefinition(USER_COMMERCIAL_CHANGED, USER_COMMERCIAL_CHANGED_VERSION),
    EventDefinition(USER_DELETION_REQUESTED, USER_DELETION_REQUESTED_VERSION),
    EventDefinition(LEGAL_HOLD_RELEASED, LEGAL_HOLD_RELEASED_VERSION),
    EventDefinition(EXPORT_REQUESTED, EXPORT_REQUESTED_VERSION),
    EventDefinition(EXPORT_READY, EXPORT_READY_VERSION),
    EventDefinition(EXPORT_EXPIRED, EXPORT_EXPIRED_VERSION),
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


def user_registered_event(*, user_id: UUID, registered_at: datetime, platform: str) -> DomainEvent:
    """`users.user.registered` v1: registration completed (informational)."""
    return DomainEvent(
        name=USER_REGISTERED,
        version=USER_REGISTERED_VERSION,
        aggregate_id=user_id,
        payload={"user_id": user_id, "registered_at": registered_at, "platform": platform},
    )


def consent_changed_event(record: ConsentRecord) -> DomainEvent:
    """`users.consent.changed` v1: a consent was granted, withdrawn or reset."""
    return DomainEvent(
        name=CONSENT_CHANGED,
        version=CONSENT_CHANGED_VERSION,
        aggregate_id=record.id,
        payload={
            "user_id": record.user_id,
            "consent_type": record.consent_type.value,
            "granted": record.granted,
            "documents": [
                {"document_type": document.document_type, "version": document.version}
                for document in record.documents
            ],
            "method": record.method.value,
            "at": record.recorded_at,
        },
    )


def age_review_queued_event(review: AgeReview) -> DomainEvent:
    """`users.age_review.queued` v1: a flagged identity retried with another date of birth."""
    return DomainEvent(
        name=AGE_REVIEW_QUEUED,
        version=AGE_REVIEW_QUEUED_VERSION,
        aggregate_id=review.id,
        payload={"review_id": review.id, "created_at": review.created_at},
    )


def user_commercial_changed_event(user_id: UUID, change: CommercialChange) -> DomainEvent:
    """`users.user.commercial_changed` v1: the Commercial badge was set or cleared
    (informational; events reads the badge live through `PersonReader`)."""
    return DomainEvent(
        name=USER_COMMERCIAL_CHANGED,
        version=USER_COMMERCIAL_CHANGED_VERSION,
        aggregate_id=user_id,
        payload={
            "user_id": user_id,
            "is_commercial": change.is_commercial,
            "set_by": change.set_by.value,
            "at": change.set_at,
        },
    )


def user_deletion_requested_event(deletion: DeletionRequested) -> DomainEvent:
    """`users.user.deletion_requested` v1: the deletion was confirmed and sign-in is blocked
    (BRQ-02 S5.1, AC8)."""
    return DomainEvent(
        name=USER_DELETION_REQUESTED,
        version=USER_DELETION_REQUESTED_VERSION,
        aggregate_id=deletion.user_id,
        payload={
            "user_id": deletion.user_id,
            "requested_at": deletion.requested_at,
            "scheduled_for": deletion.scheduled_for,
            "reason": deletion.reason.value,
        },
    )


def user_deleted_event(
    *, user_id: UUID, deleted_at: datetime, held_scopes: Sequence[HeldScope]
) -> DomainEvent:
    """`users.user.deleted` v2: the personal data is erased; the held scopes stay until their
    hold is released (BRQ-02 S5.3, A8). Emitted once per user, by the erasure job."""
    return DomainEvent(
        name=USER_DELETED,
        version=USER_DELETED_VERSION,
        aggregate_id=user_id,
        payload={
            "user_id": user_id,
            "deleted_at": deleted_at,
            "held_scopes": [_held_scope_payload(scope) for scope in held_scopes],
        },
    )


def _held_scope_payload(scope: HeldScope) -> dict[str, object]:
    """One `held_scopes` item (`_events.md`); the outbox stores the ids as text."""
    return {
        "hold_id": scope.hold_id,
        "module": scope.module,
        "object_type": scope.object_type,
        "object_ids": list(scope.object_ids),
    }


def export_requested_event(export: DataExport) -> DomainEvent:
    """`users.export.requested` v1: a data export was requested (BRQ-02 S6.2). `request_id` is
    the export id (users.md §2.8)."""
    return DomainEvent(
        name=EXPORT_REQUESTED,
        version=EXPORT_REQUESTED_VERSION,
        aggregate_id=export.id,
        payload={
            "export_id": export.id,
            "request_id": export.id,
            "user_id": export.user_id,
            "requested_at": export.requested_at,
            "due_on": export.due_on,
        },
    )


def export_ready_event(
    export: DataExport, *, ready_at: datetime, link_expires_at: datetime
) -> DomainEvent:
    """`users.export.ready` v1: the export file is built (BRQ-02 S6.2-S6.3)."""
    return DomainEvent(
        name=EXPORT_READY,
        version=EXPORT_READY_VERSION,
        aggregate_id=export.id,
        payload={
            "export_id": export.id,
            "request_id": export.id,
            "user_id": export.user_id,
            "ready_at": ready_at,
            "link_expires_at": link_expires_at,
        },
    )


def export_expired_event(export: DataExport, *, at: datetime) -> DomainEvent:
    """`users.export.expired` v1: the download link expired and the file is gone (BRQ-02
    A12)."""
    return DomainEvent(
        name=EXPORT_EXPIRED,
        version=EXPORT_EXPIRED_VERSION,
        aggregate_id=export.id,
        payload={
            "export_id": export.id,
            "request_id": export.id,
            "user_id": export.user_id,
            "at": at,
        },
    )


def legal_hold_released_event(
    *, user_id: UUID, scope: HeldScope, released_at: datetime
) -> DomainEvent:
    """`users.legal_hold.released` v1: a hold or open matter on a deleted user's data ended;
    the owning module then erases that data (adversary F9). Emitted once per released scope."""
    return DomainEvent(
        name=LEGAL_HOLD_RELEASED,
        version=LEGAL_HOLD_RELEASED_VERSION,
        aggregate_id=user_id,
        payload={
            "hold_id": scope.hold_id,
            "user_id": user_id,
            "module": scope.module,
            "object_type": scope.object_type,
            "object_ids": list(scope.object_ids),
            "released_at": released_at,
        },
    )
