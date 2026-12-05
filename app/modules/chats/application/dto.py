from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


@dataclass(frozen=True)
class PublishedEvent:
    """The fields of `events.event.published` v2 the chat needs."""

    event_id: UUID  # the meetup id, never the envelope `outbox_id`
    organizer_id: UUID
    end_at: datetime
    published_at: datetime
    is_resume: bool


class ChatPublishOutcome(StrEnum):
    CREATED = "created"
    RESUMED = "resumed"
    UNCHANGED = "unchanged"
