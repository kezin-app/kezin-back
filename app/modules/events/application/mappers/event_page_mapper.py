from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Literal
from uuid import UUID

from app.common.contracts.event_membership import (
    EventParticipationCounts,
    JoinAvailability,
    UserEventRelation,
    ViewerRelation,
)
from app.common.contracts.media import MediaImageValue
from app.modules.events.application.dto import (
    ParticipationCountsDto,
    ReviewInfoDto,
    ViewerStateDto,
)
from app.modules.events.domain.entities import Event, EventPhoto
from app.modules.events.domain.enums import EventState


def to_review_info(event: Event) -> ReviewInfoDto | None:
    """The review status the author sees while the event waits for or is held for review."""
    if event.state not in (EventState.UNDER_REVIEW, EventState.HIDDEN):
        return None
    if not event.review_reasons or event.review_requested_at is None or event.review_due_at is None:
        return None
    return ReviewInfoDto(
        reasons=event.review_reasons,
        requested_at=event.review_requested_at,
        due_at=event.review_due_at,
    )


def to_participation_counts(counts: EventParticipationCounts | None) -> ParticipationCountsDto:
    if counts is None:
        return ParticipationCountsDto(0, 0, 0, 0)
    return ParticipationCountsDto(
        confirmed_count=counts.confirmed_count,
        unconfirmed_count=counts.unconfirmed_count,
        pending_count=counts.pending_count,
        waitlist_count=counts.waitlist_count,
    )


def to_participation(
    relation: UserEventRelation | None,
) -> tuple[Literal["going", "pending"] | None, int | None]:
    """The participation status and waitlist place of a viewer relation.

    A waitlist entry has no participation status of its own: the viewer is told their place.
    """
    if relation is None:
        return None, None
    if relation.relation is ViewerRelation.GOING:
        return "going", None
    if relation.relation is ViewerRelation.PENDING:
        return "pending", None
    if relation.relation is ViewerRelation.WAITLISTED:
        return None, relation.waitlist_position
    return None, None


def to_viewer_state(
    *, relation: UserEventRelation | None, is_saved: bool, join_availability: JoinAvailability
) -> ViewerStateDto:
    status, waitlist_position = to_participation(relation)
    return ViewerStateDto(
        is_saved=is_saved,
        participation_status=status,
        waitlist_position=waitlist_position,
        join_availability=join_availability,
    )


def to_visible_photos(
    photos: Sequence[EventPhoto], images: Mapping[UUID, MediaImageValue]
) -> tuple[MediaImageValue, ...]:
    """Photos in cover order that media still shows; the author's alt text wins, and an empty
    one means none."""
    return tuple(
        replace(images[photo.media_id], alt_text=photo.alt_text.strip() or None)
        for photo in sorted(photos, key=lambda photo: photo.position)
        if photo.media_id in images
    )
