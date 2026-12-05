import logging
from datetime import date
from uuid import UUID

from app.common.exceptions.base import ApplicationError
from app.common.responses.error_response import ErrorPresentation


class EventFactsMissingError(RuntimeError):
    """The events module does not know an event a consumed event names. Raised from a subscriber
    so the delivery is retried and, after the retry limit, dead-lettered visibly; analytics never
    invents a type, a category or a capacity (analytics-design.md "Interim owner adapters")."""

    def __init__(self, event_id: UUID) -> None:
        super().__init__(f"no event facts for event_id={event_id}")
        self.event_id = event_id


class AnalyticsRangeInvalidError(ApplicationError):
    """`to` is before `from`, or more than 400 days after it (analytics.md §8)."""

    log_level = logging.INFO

    def __init__(self, first_day: date, last_day: date) -> None:
        super().__init__(
            "ANALYTICS_RANGE_INVALID",
            log_context={"from": first_day.isoformat(), "to": last_day.isoformat()},
        )


class AttendCounterNotYetVisibleError(LookupError):
    """A participant record's removal found no `attend` count to subtract. Its creation is
    delivered by another subscriber, so it may still be in backoff or uncommitted: the delivery
    fails and is retried, and after the retry limit it is dead-lettered visibly. The counter is
    never taken below zero and never left one too high by a late creation (D-ANL-3-2)."""

    def __init__(self, event_id: UUID) -> None:
        super().__init__(f"no attend count to subtract for event {event_id}")
        self.event_id = event_id


class AnalyticsBatchInvalidError(ApplicationError):
    """An ingest batch breaks a rule the schema cannot express; nothing is written (BRQ-14 A10).

    `field_name` names the item field (for example `events.3.hour`); no value is echoed or logged.
    """

    # The client drops a refused batch without telling the person (A9).
    presentation = ErrorPresentation.SILENT

    def __init__(self, field_name: str) -> None:
        super().__init__(
            "ANALYTICS_BATCH_INVALID",
            {"field_errors": [{"field_name": field_name, "message": "analytics_batch_invalid"}]},
            log_context={"field": field_name},
        )
