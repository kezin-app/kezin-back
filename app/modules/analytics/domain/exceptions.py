import logging
from datetime import date
from uuid import UUID

from app.common.exceptions.base import ApplicationError


class EventFactsMissingError(RuntimeError):
    """The events module does not know an event a consumed event names. Raised from a subscriber
    so the delivery is retried and, after the retry limit, dead-lettered visibly; analytics never
    invents a type, a category or a capacity (analytics-design.md "Interim owner adapters")."""

    def __init__(self, event_id: UUID) -> None:
        super().__init__(f"no event facts for event_id={event_id}")
        self.event_id = event_id


class AttendCounterNotYetVisibleError(LookupError):
    """A participant record's removal found no `attend` count to subtract. Its creation is
    delivered by another subscriber, so it may still be in backoff or uncommitted: the delivery
    fails and is retried, and after the retry limit it is dead-lettered visibly. The counter is
    never taken below zero and never left one too high by a late creation (D-ANL-3-2)."""

    def __init__(self, event_id: UUID) -> None:
        super().__init__(f"no attend count to subtract for event {event_id}")
        self.event_id = event_id


class AnalyticsRangeInvalidError(ApplicationError):
    """`to` is before `from`, or more than 400 days after it (analytics.md §8)."""

    log_level = logging.INFO

    def __init__(self, first_day: date, last_day: date) -> None:
        super().__init__(
            "ANALYTICS_RANGE_INVALID",
            log_context={"from": first_day.isoformat(), "to": last_day.isoformat()},
        )
