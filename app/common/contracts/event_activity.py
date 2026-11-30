"""Event activity port. Owner: events. Consumers: places, catalogs.

Until the events epic, catalogs binds it to an interim adapter that reports no events.
"""

from collections.abc import Mapping, Sequence
from typing import Protocol
from uuid import UUID


class EventActivityReader(Protocol):
    async def count_upcoming_public_events_by_place(
        self, place_ids: Sequence[UUID]
    ) -> Mapping[UUID, int]: ...

    async def count_upcoming_public_events_by_category(
        self, city_id: UUID
    ) -> Mapping[UUID, int]: ...
