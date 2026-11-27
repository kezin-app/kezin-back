"""Feed preferences port. Owner: users. Consumer: events (personalized feed, BRQ-03 S1.2, S2.3)."""

from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID


@dataclass(frozen=True)
class FeedPreferences:
    mode: Literal["personalized", "non_personalized"]
    interest_ids: tuple[UUID, ...]
    city_id: UUID | None
    district_id: UUID | None  # always None: the profile has no district (BRQ-02 4.7)


class FeedPreferencesReader(Protocol):
    async def get_feed_preferences(self, user_id: UUID) -> FeedPreferences: ...
