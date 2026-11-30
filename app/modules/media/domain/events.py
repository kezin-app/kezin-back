"""Events media emits through the platform outbox (`_events.md`); registered in app/core."""

from typing import Final
from uuid import UUID

from app.common.events.envelope import DomainEvent, EventDefinition
from app.modules.media.domain.enums import ImagePurpose, RejectionReason

MEDIA_REJECTED: Final = "media.media.rejected"
MEDIA_REJECTED_VERSION: Final = 1

MEDIA_EVENTS: Final = (EventDefinition(MEDIA_REJECTED, MEDIA_REJECTED_VERSION),)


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
