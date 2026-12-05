from uuid import UUID


class EventFactsMissingError(RuntimeError):
    """The events module does not know an event a consumed event names. Raised from a subscriber
    so the delivery is retried and, after the retry limit, dead-lettered visibly; analytics never
    invents a type, a category or a capacity (analytics-design.md "Interim owner adapters")."""

    def __init__(self, event_id: UUID) -> None:
        super().__init__(f"no event facts for event_id={event_id}")
        self.event_id = event_id
