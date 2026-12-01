"""The contract's `EventRef` (components/common.yaml), embedded by any module.

Built from the `EventReader` value (`app/common/contracts/event_facts.py`).
"""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.common.contracts.event_facts import EventRefValue


class EventType(StrEnum):
    PUBLIC = "public"
    PRIVATE = "private"


class EventState(StrEnum):
    DRAFT = "draft"
    UNDER_REVIEW = "under_review"
    PUBLISHED = "published"
    HIDDEN = "hidden"
    CANCELLED = "cancelled"
    COMPLETED = "completed"


class EventRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    title: str = Field(..., min_length=5, max_length=80)
    type: EventType
    state: EventState
    start_at: datetime
    end_at: datetime

    @classmethod
    def from_value(cls, value: EventRefValue) -> EventRef:
        return cls(
            event_id=value.event_id,
            title=value.title,
            type=EventType(value.type),
            state=EventState(value.state),
            start_at=value.start_at,
            end_at=value.end_at,
        )
