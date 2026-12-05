"""`EventActivityReader` over the events tables (BRQ-04 S7.2, R13; BRQ-03 S4.1).

Counts Public events that are published, not deleted and have not started. Every requested place
has a count (zero when it has none); a category without such an event is absent.
"""

from collections.abc import Mapping, Sequence
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from app.common.clock import Clock, utc_now
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.events.domain.interfaces.repositories import EventRepository


class EventsEventActivityReader:
    def __init__(self, events: EventRepository, clock: Clock = utc_now) -> None:
        self._events = events
        self._clock = clock

    async def count_upcoming_public_events_by_place(
        self, place_ids: Sequence[UUID]
    ) -> Mapping[UUID, int]:
        try:
            wanted = list(dict.fromkeys(place_ids))
            counts = await self._events.count_upcoming_public_by_place(wanted, self._clock())
        except SQLAlchemyError as exc:
            raise DependencyUnavailableError("database") from exc
        return {place_id: counts.get(place_id, 0) for place_id in wanted}

    async def count_upcoming_public_events_by_category(self, city_id: UUID) -> Mapping[UUID, int]:
        try:
            return await self._events.count_upcoming_public_by_category(city_id, self._clock())
        except SQLAlchemyError as exc:
            raise DependencyUnavailableError("database") from exc
