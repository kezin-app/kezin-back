from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, RootModel

from app.common.responses.event_ref import EventType

# `attend` is counted on the server only and is not a client name (Q-ANALYTICS-1).
AnalyticsEventName = Literal[
    "screen_view", "event_view", "join", "confirm", "create", "publish", "report", "share_opened"
]


class AnalyticsScreen(RootModel[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,39}$")]]):
    """Screen route name from a fixed client list (e.g. feed, event_detail); never contains ids."""


class AnalyticsEventItem(BaseModel):
    """Occurrences of one name in one UTC hour with non-identifying parameters (S4 step 2)."""

    model_config = ConfigDict(extra="forbid")

    name: AnalyticsEventName
    hour: datetime = Field(
        description=(
            "Start of the UTC hour of the occurrence (minutes and seconds zero); "
            "not older than 48 h."
        )
    )
    screen: AnalyticsScreen | None = Field(description="Only for screen_view.")
    category_id: UUID | None = Field(description="Event category (catalog id, not personal data).")
    event_type: EventType | None
    count: int = Field(
        ge=1,
        le=100,
        description="Occurrences pre-aggregated on the device for this hour and parameters.",
    )


class AnalyticsEventBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    events: list[AnalyticsEventItem] = Field(min_length=1, max_length=100)
