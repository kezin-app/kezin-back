"""Events the events module emits through the platform outbox (`_events.md`); registered in
`app/core/dependencies.py`.

The builders arrive with the stories that emit each event. `events.event.data_purged` is
reserved: it is declared so consumers may be written against it, and nothing emits it in the MVP
(Decision Q-EVENTS-8, DECISIONS.md).
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Final
from uuid import UUID

from app.common.events.envelope import DomainEvent, EventDefinition
from app.modules.events.domain.entities import Event
from app.modules.events.domain.enums import EventState, PublishVia, ReviewReason

EVENT_PUBLISHED: Final = "events.event.published"
EVENT_PUBLISHED_VERSION: Final = 2
EVENT_REVIEW_REQUESTED: Final = "events.event.review_requested"
EVENT_REVIEW_REQUESTED_VERSION: Final = 2
EVENT_REVIEW_DECLINED: Final = "events.event.review_declined"
EVENT_REVIEW_DECLINED_VERSION: Final = 1
EVENT_CHANGED: Final = "events.event.changed"
EVENT_CHANGED_VERSION: Final = 2
EVENT_HIDDEN: Final = "events.event.hidden"
EVENT_HIDDEN_VERSION: Final = 2
EVENT_UNPUBLISHED: Final = "events.event.unpublished"
EVENT_UNPUBLISHED_VERSION: Final = 2
EVENT_CANCELLED: Final = "events.event.cancelled"
EVENT_CANCELLED_VERSION: Final = 2
EVENT_STARTED: Final = "events.event.started"
EVENT_STARTED_VERSION: Final = 1
EVENT_COMPLETED: Final = "events.event.completed"
EVENT_COMPLETED_VERSION: Final = 1
EVENT_DELETED: Final = "events.event.deleted"
EVENT_DELETED_VERSION: Final = 1
EVENT_PLACE_HOURS_CONFLICT_DETECTED: Final = "events.event.place_hours_conflict_detected"
EVENT_PLACE_HOURS_CONFLICT_DETECTED_VERSION: Final = 1
EVENT_PHOTO_REMOVED: Final = "events.event.photo_removed"
EVENT_PHOTO_REMOVED_VERSION: Final = 1
EVENT_DATA_PURGED: Final = "events.event.data_purged"  # reserved, never emitted
EVENT_DATA_PURGED_VERSION: Final = 1
MODERATION_ACTION_REJECTED: Final = "events.moderation_action.rejected"
MODERATION_ACTION_REJECTED_VERSION: Final = 1

# Declared but never emitted; a test asserts that no emit path names them.
RESERVED_EVENTS: Final = frozenset({EVENT_DATA_PURGED})

EVENTS_EVENTS: Final = (
    EventDefinition(EVENT_PUBLISHED, EVENT_PUBLISHED_VERSION),
    EventDefinition(EVENT_REVIEW_REQUESTED, EVENT_REVIEW_REQUESTED_VERSION),
    EventDefinition(EVENT_REVIEW_DECLINED, EVENT_REVIEW_DECLINED_VERSION),
    EventDefinition(EVENT_CHANGED, EVENT_CHANGED_VERSION),
    EventDefinition(EVENT_HIDDEN, EVENT_HIDDEN_VERSION),
    EventDefinition(EVENT_UNPUBLISHED, EVENT_UNPUBLISHED_VERSION),
    EventDefinition(EVENT_CANCELLED, EVENT_CANCELLED_VERSION),
    EventDefinition(EVENT_STARTED, EVENT_STARTED_VERSION),
    EventDefinition(EVENT_COMPLETED, EVENT_COMPLETED_VERSION),
    EventDefinition(EVENT_DELETED, EVENT_DELETED_VERSION),
    EventDefinition(
        EVENT_PLACE_HOURS_CONFLICT_DETECTED, EVENT_PLACE_HOURS_CONFLICT_DETECTED_VERSION
    ),
    EventDefinition(EVENT_PHOTO_REMOVED, EVENT_PHOTO_REMOVED_VERSION),
    EventDefinition(EVENT_DATA_PURGED, EVENT_DATA_PURGED_VERSION),
    EventDefinition(MODERATION_ACTION_REJECTED, MODERATION_ACTION_REJECTED_VERSION),
)


def event_published_event(
    event: Event, *, via: PublishVia, is_resume: bool, published_at: datetime, review_round: int
) -> DomainEvent:
    """`events.event.published` v2 (events.md §6.1): a first publication or a resume."""
    return DomainEvent(
        name=EVENT_PUBLISHED,
        version=EVENT_PUBLISHED_VERSION,
        aggregate_id=event.id,
        payload={
            "event_id": event.id,
            "organizer_id": event.organizer_id,
            "type": event.type.value,
            "occurred_at": published_at,
            "title": event.title,
            "category_id": event.category_id,
            "city_id": event.city_id,
            "start_at": event.start_at,
            "end_at": event.end_at,
            "capacity": event.capacity,
            "published_at": published_at,
            "via": via.value,
            "is_resume": is_resume,
            "review_round": review_round,
            "post_review_flagged": event.post_review_flagged,
        },
    )


def event_review_requested_event(
    event: Event,
    *,
    reasons: tuple[ReviewReason, ...],
    is_resume: bool,
    requested_at: datetime,
    target_due_at: datetime,
    due_at: datetime,
    review_round: int,
) -> DomainEvent:
    """`events.event.review_requested` v2: a publish or resubmission routed to review."""
    return DomainEvent(
        name=EVENT_REVIEW_REQUESTED,
        version=EVENT_REVIEW_REQUESTED_VERSION,
        aggregate_id=event.id,
        payload={
            "event_id": event.id,
            "organizer_id": event.organizer_id,
            "type": event.type.value,
            "occurred_at": requested_at,
            "title": event.title,
            "reasons": [reason.value for reason in reasons],
            "review_round": review_round,
            "is_resume": is_resume,
            "requested_at": requested_at,
            "target_due_at": target_due_at,
            "due_at": due_at,
            "always_review": event.always_review,
        },
    )


def event_deleted_event(event: Event, *, deleted_at: datetime) -> DomainEvent:
    """`events.event.deleted` v1: the author deleted a returned draft that was never published."""
    return DomainEvent(
        name=EVENT_DELETED,
        version=EVENT_DELETED_VERSION,
        aggregate_id=event.id,
        payload={
            "event_id": event.id,
            "organizer_id": event.organizer_id,
            "type": event.type.value,
            "occurred_at": deleted_at,
            "deleted_at": deleted_at,
        },
    )


def event_changed_event(
    event: Event,
    *,
    changed_fields: tuple[str, ...],
    old: Mapping[str, object],
    new: Mapping[str, object],
    schedule_or_place_changed: bool,
    capacity_old: int,
    joined_user_ids: tuple[UUID, ...],
    waitlisted_user_ids: tuple[UUID, ...],
    changed_at: datetime,
) -> DomainEvent:
    """`events.event.changed` v2 (events.md §6.1): an edit of a published or under-review event.
    `old` and `new` hold `start_at`, `end_at`, `location_text` and `meeting_point_text`."""
    return DomainEvent(
        name=EVENT_CHANGED,
        version=EVENT_CHANGED_VERSION,
        aggregate_id=event.id,
        payload={
            "event_id": event.id,
            "organizer_id": event.organizer_id,
            "type": event.type.value,
            "occurred_at": changed_at,
            "changed_fields": list(changed_fields),
            "old": dict(old),
            "new": dict(new),
            "schedule_or_place_changed": schedule_or_place_changed,
            "capacity_old": capacity_old,
            "capacity_new": event.capacity,
            "joined_user_ids": list(joined_user_ids),
            "waitlisted_user_ids": list(waitlisted_user_ids),
            "changed_at": changed_at,
        },
    )


def event_hidden_event(
    event: Event,
    *,
    reason_kind: str,
    reason: str,
    case_id: UUID | None,
    action_id: UUID | None,
    matched_stop_word_ids: tuple[UUID, ...],
    joined_user_ids: tuple[UUID, ...],
    waitlisted_user_ids: tuple[UUID, ...],
    hidden_at: datetime,
) -> DomainEvent:
    """`events.event.hidden` v2: a stop-word match after publication, a moderator hide or a
    removal."""
    return DomainEvent(
        name=EVENT_HIDDEN,
        version=EVENT_HIDDEN_VERSION,
        aggregate_id=event.id,
        payload={
            "event_id": event.id,
            "organizer_id": event.organizer_id,
            "type": event.type.value,
            "occurred_at": hidden_at,
            "reason_kind": reason_kind,
            "reason": reason,
            "case_id": case_id,
            "action_id": action_id,
            "matched_stop_word_ids": list(matched_stop_word_ids),
            "joined_user_ids": list(joined_user_ids),
            "waitlisted_user_ids": list(waitlisted_user_ids),
            "hidden_at": hidden_at,
        },
    )


def event_cancelled_event(
    event: Event,
    *,
    previous_state: EventState,
    reason_code: str,
    reason_text: str | None,
    cancelled_by: str,
    counted_in_reputation: bool,
    joined_user_ids: tuple[UUID, ...],
    waitlisted_user_ids: tuple[UUID, ...],
    cancelled_at: datetime,
) -> DomainEvent:
    """`events.event.cancelled` v2: an organizer, moderator or system cancellation. The audience
    is the snapshot `set_joinable(False)` returned in the same transaction (AD-4)."""
    return DomainEvent(
        name=EVENT_CANCELLED,
        version=EVENT_CANCELLED_VERSION,
        aggregate_id=event.id,
        payload={
            "event_id": event.id,
            "organizer_id": event.organizer_id,
            "type": event.type.value,
            "occurred_at": cancelled_at,
            "previous_state": previous_state.value,
            "reason_code": reason_code,
            "reason_text": reason_text,
            "cancelled_by": cancelled_by,
            "counted_in_reputation": counted_in_reputation,
            "start_at": event.start_at,
            "joined_user_ids": list(joined_user_ids),
            "waitlisted_user_ids": list(waitlisted_user_ids),
            "cancelled_at": cancelled_at,
        },
    )


def event_started_event(event: Event, *, started_at: datetime) -> DomainEvent:
    """`events.event.started` v1: the start of a published event was reached (job
    `events.emit_started`; informational)."""
    return DomainEvent(
        name=EVENT_STARTED,
        version=EVENT_STARTED_VERSION,
        aggregate_id=event.id,
        payload={
            "event_id": event.id,
            "organizer_id": event.organizer_id,
            "type": event.type.value,
            "occurred_at": started_at,
            "start_at": event.start_at,
        },
    )


def event_completed_event(event: Event, *, completed_at: datetime) -> DomainEvent:
    """`events.event.completed` v1: a published event became `completed` 24 hours after its end
    (job `events.complete_finished`; informational)."""
    return DomainEvent(
        name=EVENT_COMPLETED,
        version=EVENT_COMPLETED_VERSION,
        aggregate_id=event.id,
        payload={
            "event_id": event.id,
            "organizer_id": event.organizer_id,
            "type": event.type.value,
            "occurred_at": completed_at,
            "end_at": event.end_at,
            "completed_at": completed_at,
        },
    )


def event_photo_removed_event(
    event: Event, *, media_id: UUID, reason_code: str, removed_at: datetime
) -> DomainEvent:
    """`events.event.photo_removed` v1: an attached photo was rejected or hidden (BRQ-04 A17)."""
    return DomainEvent(
        name=EVENT_PHOTO_REMOVED,
        version=EVENT_PHOTO_REMOVED_VERSION,
        aggregate_id=event.id,
        payload={
            "event_id": event.id,
            "organizer_id": event.organizer_id,
            "type": event.type.value,
            "occurred_at": removed_at,
            "media_id": media_id,
            "reason_code": reason_code,
        },
    )


def event_place_hours_conflict_detected_event(
    event: Event, *, place_id: UUID, detected_at: datetime
) -> DomainEvent:
    """`events.event.place_hours_conflict_detected` v1: the place's hours changed and an
    upcoming event is now outside them (BRQ-04 A20)."""
    return DomainEvent(
        name=EVENT_PLACE_HOURS_CONFLICT_DETECTED,
        version=EVENT_PLACE_HOURS_CONFLICT_DETECTED_VERSION,
        aggregate_id=event.id,
        payload={
            "event_id": event.id,
            "organizer_id": event.organizer_id,
            "type": event.type.value,
            "occurred_at": detected_at,
            "place_id": place_id,
            "start_at": event.start_at,
            "end_at": event.end_at,
        },
    )


def event_review_declined_event(
    event: Event,
    *,
    reason: str,
    rule_code: str | None,
    actor_id: UUID | None,
    case_id: UUID | None,
    declined_at: datetime,
) -> DomainEvent:
    """`events.event.review_declined` v1: a moderator declined the review."""
    return DomainEvent(
        name=EVENT_REVIEW_DECLINED,
        version=EVENT_REVIEW_DECLINED_VERSION,
        aggregate_id=event.id,
        payload={
            "event_id": event.id,
            "organizer_id": event.organizer_id,
            "type": event.type.value,
            "occurred_at": declined_at,
            "reason": reason,
            "rule_code": rule_code,
            "actor_id": actor_id,
            "case_id": case_id,
        },
    )


def event_unpublished_event(
    event: Event,
    *,
    previous_state: EventState,
    reason: str,
    actor_kind: str,
    by_account_status: bool,
    case_id: UUID | None,
    action_id: UUID | None,
    joined_user_ids: tuple[UUID, ...],
    waitlisted_user_ids: tuple[UUID, ...],
    unpublished_at: datetime,
) -> DomainEvent:
    """`events.event.unpublished` v2: a moderator unpublish, or the owner's suspension or ban."""
    return DomainEvent(
        name=EVENT_UNPUBLISHED,
        version=EVENT_UNPUBLISHED_VERSION,
        aggregate_id=event.id,
        payload={
            "event_id": event.id,
            "organizer_id": event.organizer_id,
            "type": event.type.value,
            "occurred_at": unpublished_at,
            "previous_state": previous_state.value,
            "reason": reason,
            "actor_kind": actor_kind,
            "by_account_status": by_account_status,
            "case_id": case_id,
            "action_id": action_id,
            "joined_user_ids": list(joined_user_ids),
            "waitlisted_user_ids": list(waitlisted_user_ids),
            "unpublished_at": unpublished_at,
        },
    )


def moderation_action_rejected_event(
    event: Event,
    *,
    action_id: UUID,
    action_type: str,
    expected_state: str | None,
    reason: str,
    rejected_at: datetime,
) -> DomainEvent:
    """`events.moderation_action.rejected` v1: a moderation action no longer matched the event's
    state or review round (reason `state_changed`, `review_round_changed`, `already_applied`)."""
    return DomainEvent(
        name=MODERATION_ACTION_REJECTED,
        version=MODERATION_ACTION_REJECTED_VERSION,
        aggregate_id=event.id,
        payload={
            "event_id": event.id,
            "organizer_id": event.organizer_id,
            "type": event.type.value,
            "occurred_at": rejected_at,
            "action_id": action_id,
            "action_type": action_type,
            "expected_state": expected_state,
            "current_state": event.state.value,
            "reason": reason,
            "rejected_at": rejected_at,
        },
    )
