from app.common.contracts.event_facts import EventFacts, EventRefValue


def to_event_ref(facts: EventFacts) -> EventRefValue:
    """The contract's `EventRef` from the `EventReader` facts of the chat's event."""
    return EventRefValue(
        event_id=facts.event_id,
        title=facts.title,
        type=facts.type,
        state=facts.state,
        start_at=facts.start_at,
        end_at=facts.end_at,
    )
