"""`OrganizerEventStatsReader` over the events tables (D-E14-7; BRQ-02 R15; BRQ-04 A8, R9).

`events_created` counts events with `first_published_at` set and not deleted (Decision
Q-EVENTS-5); `events_held` the completed ones. `cancellations_90d` sums the counted cancellations
of the last 90 days (force majeure shown separately, BRQ-02 S2.1) and the `event_changes` rows
that count as a cancellation (A8). A user who organized nothing has all zeros.
"""

from collections.abc import Mapping, Sequence
from datetime import timedelta
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from app.common.clock import Clock, utc_now
from app.common.contracts.organizer_event_stats import OrganizerEventStats
from app.common.exceptions.base import DependencyUnavailableError
from app.modules.events.domain.interfaces.repositories import EventRepository

STATS_WINDOW = timedelta(days=90)
_NO_EVENTS = OrganizerEventStats(
    events_created=0, events_held=0, cancellations_90d=0, force_majeure_cancellations_90d=0
)


class EventsOrganizerEventStatsReader:
    def __init__(self, events: EventRepository, clock: Clock = utc_now) -> None:
        self._events = events
        self._clock = clock

    async def get_stats(self, user_ids: Sequence[UUID]) -> Mapping[UUID, OrganizerEventStats]:
        wanted = list(dict.fromkeys(user_ids))
        try:
            records = await self._events.get_organizer_stats(wanted, self._clock() - STATS_WINDOW)
        except SQLAlchemyError as exc:
            raise DependencyUnavailableError("database") from exc
        return {
            user_id: (
                OrganizerEventStats(
                    events_created=records[user_id].events_created,
                    events_held=records[user_id].events_held,
                    cancellations_90d=records[user_id].counted_cancellations
                    + records[user_id].counted_changes,
                    force_majeure_cancellations_90d=records[user_id].force_majeure_cancellations,
                )
                if user_id in records
                else _NO_EVENTS
            )
            for user_id in wanted
        }
