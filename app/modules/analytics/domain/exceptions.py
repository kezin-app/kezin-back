from uuid import UUID


class AnalyticsEventFactsMissingError(LookupError):
    """`EventReader` knows nothing of the event a consumed event names (analytics-design.md,
    interim owner adapters). The delivery fails, is retried and, after the retry limit, is
    dead-lettered visibly; analytics never invents a type, a category or a day."""

    def __init__(self, event_id: UUID) -> None:
        super().__init__(f"no event facts for event {event_id}")
        self.event_id = event_id
