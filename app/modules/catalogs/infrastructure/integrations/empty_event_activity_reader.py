"""INTERIM (epic 4): stands in for events `EventActivityReader` until the events epic.

No event exists yet, so every count is zero. Places (epic 11) bind this adapter too; the events
epic rebinds the port and deletes it.
"""

from collections.abc import Mapping, Sequence
from uuid import UUID


class EmptyEventActivityReader:
    """INTERIM (epic 4): stands in for events `EventActivityReader` until the events epic."""

    async def count_upcoming_public_events_by_place(
        self, place_ids: Sequence[UUID]
    ) -> Mapping[UUID, int]:
        return dict.fromkeys(place_ids, 0)

    async def count_upcoming_public_events_by_category(self, city_id: UUID) -> Mapping[UUID, int]:
        return {}
