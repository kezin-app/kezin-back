"""Events media emits through the platform outbox (`_events.md`); registered in app/core."""

from datetime import datetime
from typing import Final
from uuid import UUID

from app.common.events.envelope import DomainEvent, EventDefinition
from app.modules.media.domain.enums import ImagePurpose, RejectionReason

MEDIA_REJECTED: Final = "media.media.rejected"
MEDIA_REJECTED_VERSION: Final = 1

MEDIA_HIDDEN: Final = "media.media.hidden"
MEDIA_HIDDEN_VERSION: Final = 1
MEDIA_RESTORED: Final = "media.media.restored"
MEDIA_RESTORED_VERSION: Final = 1

MEDIA_EVENTS: Final = (
    EventDefinition(MEDIA_REJECTED, MEDIA_REJECTED_VERSION),
    EventDefinition(MEDIA_HIDDEN, MEDIA_HIDDEN_VERSION),
    EventDefinition(MEDIA_RESTORED, MEDIA_RESTORED_VERSION),
)


def media_rejected_event(
    media_id: UUID, owner_id: UUID, purpose: ImagePurpose, reason: RejectionReason
) -> DomainEvent:
    """`media.media.rejected` v1: processing refused the file; an owner drops its reference."""
    return DomainEvent(
        name=MEDIA_REJECTED,
        version=MEDIA_REJECTED_VERSION,
        aggregate_id=media_id,
        payload={
            "media_id": media_id,
            "owner_id": owner_id,
            "purpose": purpose.value,
            "reason_code": reason.value,
        },
    )


def media_hidden_event(
    media_id: UUID, owner_id: UUID, purpose: ImagePurpose, action_id: UUID, at: datetime
) -> DomainEvent:
    """`media.media.hidden` v1: moderation hid the file; owners read visibility live."""
    return DomainEvent(
        name=MEDIA_HIDDEN,
        version=MEDIA_HIDDEN_VERSION,
        aggregate_id=media_id,
        payload={
            "media_id": media_id,
            "owner_id": owner_id,
            "purpose": purpose.value,
            "action_id": action_id,
            "at": at,
        },
    )


def media_restored_event(
    media_id: UUID, owner_id: UUID, purpose: ImagePurpose, at: datetime
) -> DomainEvent:
    """`media.media.restored` v1: moderation restored the file."""
    return DomainEvent(
        name=MEDIA_RESTORED,
        version=MEDIA_RESTORED_VERSION,
        aggregate_id=media_id,
        payload={
            "media_id": media_id,
            "owner_id": owner_id,
            "purpose": purpose.value,
            "at": at,
        },
    )
