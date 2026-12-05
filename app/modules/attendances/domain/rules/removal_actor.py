"""Who removed a record, as `attendances.record.removed` spells it (`_events.md`: organizer or
staff). The log keeps its own actor kinds (`organizer`, `moderator`)."""

from app.modules.attendances.domain.enums import CorrectionActorKind

_EVENT_ACTOR_KINDS = {
    CorrectionActorKind.ORGANIZER: "organizer",
    CorrectionActorKind.MODERATOR: "staff",
}


def removal_event_actor_kind(actor_kind: CorrectionActorKind) -> str:
    """Only the Organizer (inside the window) and staff (after it) remove records; any other
    actor is a programming error."""
    try:
        return _EVENT_ACTOR_KINDS[actor_kind]
    except KeyError:
        raise ValueError(f"{actor_kind} does not remove attendance records") from None
