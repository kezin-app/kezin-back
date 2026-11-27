"""What the deletion confirmation shows (BRQ-02 S5.1, R7; users.yaml
`UserDeletionPreviewResponse`)."""

from collections.abc import Mapping, Sequence
from typing import Final
from uuid import UUID

from app.common.contracts.event_membership import (
    EventParticipationCounts,
    UserActiveParticipationCounts,
)
from app.modules.users.domain.entities import DeletionPreview

# Personal data is erased within 15 working days of the request (BRQ-02 R7; BR-141).
ERASURE_WORKING_DAYS: Final = 15


def deletion_preview(
    organized_event_ids: Sequence[UUID],
    event_counts: Mapping[UUID, EventParticipationCounts],
    own_participations: UserActiveParticipationCounts,
) -> DeletionPreview:
    """The consequences of deleting the account now.

    The organized events are counted once each. The notified participants are the going
    participants of those events; an event without counts adds none. The user's active joins
    are their going participations plus their pending requests; waitlist entries are separate.
    """
    event_ids = set(organized_event_ids)
    return DeletionPreview(
        future_organized_events=len(event_ids),
        notified_participants=sum(
            event_counts[event_id].going_count for event_id in event_ids if event_id in event_counts
        ),
        active_joins=own_participations.going_count + own_participations.pending_count,
        waitlist_entries=own_participations.waitlist_count,
        erasure_working_days=ERASURE_WORKING_DAYS,
    )
