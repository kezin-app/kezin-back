"""Payloads of the events events reports consumes (`_events.md`). The outbox stores ids and times
as text, so every field is parsed here; a malformed payload raises and the delivery is retried,
never applied half."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID


def _uuid(payload: Mapping[str, Any], key: str) -> UUID:
    return UUID(str(payload[key]))


def _time(payload: Mapping[str, Any], key: str) -> datetime:
    return datetime.fromisoformat(str(payload[key]))


@dataclass(frozen=True)
class ReviewRequested:
    event_id: UUID
    organizer_id: UUID
    title: str
    reasons: tuple[str, ...]
    review_round: int
    requested_at: datetime
    target_due_at: datetime
    due_at: datetime


@dataclass(frozen=True)
class EventPublished:
    event_id: UUID
    via: str
    review_round: int
    post_review_flagged: bool
    organizer_id: UUID
    title: str
    published_at: datetime


@dataclass(frozen=True)
class EventHidden:
    event_id: UUID
    organizer_id: UUID
    reason_kind: str
    matched_stop_word_ids: tuple[UUID, ...]
    hidden_at: datetime


@dataclass(frozen=True)
class EventUnpublished:
    event_id: UUID
    previous_state: str


@dataclass(frozen=True)
class ActionRejected:
    action_id: UUID
    event_id: UUID
    action_type: str
    reason: str
    rejected_at: datetime


def parse_review_requested(payload: Mapping[str, Any]) -> ReviewRequested:
    return ReviewRequested(
        event_id=_uuid(payload, "event_id"),
        organizer_id=_uuid(payload, "organizer_id"),
        title=str(payload["title"]),
        reasons=tuple(str(reason) for reason in payload.get("reasons", ())),
        review_round=int(payload["review_round"]),
        requested_at=_time(payload, "requested_at"),
        target_due_at=_time(payload, "target_due_at"),
        due_at=_time(payload, "due_at"),
    )


def parse_event_published(payload: Mapping[str, Any]) -> EventPublished:
    return EventPublished(
        event_id=_uuid(payload, "event_id"),
        via=str(payload["via"]),
        review_round=int(payload["review_round"]),
        post_review_flagged=bool(payload["post_review_flagged"]),
        organizer_id=_uuid(payload, "organizer_id"),
        title=str(payload["title"]),
        published_at=_time(payload, "published_at"),
    )


def parse_event_hidden(payload: Mapping[str, Any]) -> EventHidden:
    return EventHidden(
        event_id=_uuid(payload, "event_id"),
        organizer_id=_uuid(payload, "organizer_id"),
        reason_kind=str(payload["reason_kind"]),
        matched_stop_word_ids=tuple(UUID(str(i)) for i in payload.get("matched_stop_word_ids", ())),
        hidden_at=_time(payload, "hidden_at"),
    )


def parse_event_unpublished(payload: Mapping[str, Any]) -> EventUnpublished:
    return EventUnpublished(
        event_id=_uuid(payload, "event_id"), previous_state=str(payload["previous_state"])
    )


def parse_action_rejected(payload: Mapping[str, Any]) -> ActionRejected:
    return ActionRejected(
        action_id=_uuid(payload, "action_id"),
        event_id=_uuid(payload, "event_id"),
        action_type=str(payload["action_type"]),
        reason=str(payload["reason"]),
        rejected_at=_time(payload, "rejected_at"),
    )
