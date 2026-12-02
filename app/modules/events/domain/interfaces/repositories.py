from collections.abc import Mapping, Sequence
from typing import Protocol
from uuid import UUID

from app.modules.events.domain.entities import EventMembershipFacts


class EventRepository(Protocol):
    async def get_membership_facts(
        self, event_ids: Sequence[UUID]
    ) -> Mapping[UUID, EventMembershipFacts]:
        """The facts of the events that exist and are not deleted; unknown ids are absent."""
        ...
