"""Who removed a record, as `attendances.record.removed` spells it (`_events.md`: organizer or
staff). The log keeps its own actor kinds (`organizer`, `moderator`)."""

from app.modules.attendances.domain.enums import ActorKind, CorrectionActorKind

_EVENT_ACTOR_KINDS = {
    CorrectionActorKind.ORGANIZER: ActorKind.ORGANIZER,
    CorrectionActorKind.MODERATOR: ActorKind.STAFF,
}


def removal_event_actor_kind(actor_kind: CorrectionActorKind) -> ActorKind:
    """Only the Organizer (inside the window) and staff (after it) remove records; any other
    actor is a programming error."""
    try:
        return _EVENT_ACTOR_KINDS[actor_kind]
    except KeyError:
        raise ValueError(f"{actor_kind} does not remove attendance records") from None
