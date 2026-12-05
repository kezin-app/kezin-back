"""`participations.*` deliveries for the plans tests (story 18-2). Payloads come from the
producer's own event builders and go through the outbox JSON conversion, so a payload change in
participations breaks the plans tests. The envelope order (`aggregate_id`, `aggregate_seq`) is
set by each test."""

from datetime import timedelta
from uuid import UUID, uuid4

from app.common.events.envelope import DomainEvent, EventEnvelope
from app.common.events.json_safe import to_json_safe
from app.modules.participations.domain.entities import Participation, WaitingEntry
from app.modules.participations.domain.enums import (
    EndReason,
    ExpiryReason,
    JoinPath,
    ParticipationStatus,
)
from app.modules.participations.domain.events import (
    join_request_approved_event,
    join_request_cancelled_event,
    join_request_created_event,
    join_request_declined_event,
    join_request_expired_event,
    participation_ended_event,
    participation_joined_event,
    waitlist_closed_event,
    waitlist_joined_event,
    waitlist_left_event,
)
from tests.plans.fakes import NOW

# A start the payloads carry that no item may take (times come from `EventReader`).
PAYLOAD_START = NOW + timedelta(days=30)


def participation(
    event_id: UUID,
    user_id: UUID,
    *,
    participation_id: UUID | None = None,
    status: ParticipationStatus = ParticipationStatus.GOING,
    join_path: JoinPath = JoinPath.OPEN,
    end_reason: EndReason | None = None,
) -> Participation:
    return Participation(
        id=participation_id or uuid4(),
        event_id=event_id,
        user_id=user_id,
        status=status,
        join_path=join_path,
        via_reliability_restriction=False,
        requested_at=NOW if join_path is JoinPath.APPROVAL else None,
        decision=None,
        decided_by=None,
        decided_at=None,
        expiry_reason=None,
        joined_at=NOW,
        left_at=None,
        end_reason=end_reason,
        late_withdrawal=False,
        created_at=NOW,
    )


def waiting_entry(
    event_id: UUID, user_id: UUID, *, request_id: UUID | None = None, entry_id: UUID | None = None
) -> WaitingEntry:
    return WaitingEntry(
        id=entry_id or uuid4(),
        event_id=event_id,
        user_id=user_id,
        participation_id=request_id,
        is_priority=request_id is not None,
        created_at=NOW,
        position=1,
    )


def envelope(event: DomainEvent, *, seq: int = 1, outbox_id: UUID | None = None) -> EventEnvelope:
    return EventEnvelope(
        outbox_id=outbox_id or uuid4(),
        name=event.name,
        version=event.version,
        occurred_at=NOW,
        aggregate_type=event.aggregate_type,
        aggregate_id=event.aggregate_id,
        aggregate_seq=seq,
        payload=to_json_safe(dict(event.payload), "payload"),
    )


def request_created(request: Participation, *, seq: int = 1) -> EventEnvelope:
    return envelope(
        join_request_created_event(
            request, event_title="Board games night", organizer_id=uuid4(), created_at=NOW
        ),
        seq=seq,
    )


def request_approved(
    request: Participation, *, outcome: str, seq: int = 2, entry_id: UUID | None = None
) -> EventEnvelope:
    return envelope(
        join_request_approved_event(
            request, outcome=outcome, waitlist_entry_id=entry_id, decided_at=NOW
        ),
        seq=seq,
    )


def request_declined(request: Participation, *, seq: int = 2) -> EventEnvelope:
    return envelope(join_request_declined_event(request, decided_at=NOW), seq=seq)


def request_cancelled(request: Participation, *, seq: int = 2) -> EventEnvelope:
    return envelope(join_request_cancelled_event(request, cancelled_at=NOW), seq=seq)


def request_expired(request: Participation, *, seq: int = 2) -> EventEnvelope:
    return envelope(
        join_request_expired_event(request, reason=ExpiryReason.EVENT_STARTED, expired_at=NOW),
        seq=seq,
    )


def joined(joined_participation: Participation, *, seq: int = 1) -> EventEnvelope:
    return envelope(
        participation_joined_event(
            joined_participation, joined_at=NOW, event_start_at=PAYLOAD_START
        ),
        seq=seq,
    )


def ended(ended_participation: Participation, *, seq: int = 2) -> EventEnvelope:
    return envelope(
        participation_ended_event(
            ended_participation, was_confirmed=False, after_organizer_change=False, ended_at=NOW
        ),
        seq=seq,
    )


def waitlist_joined(entry: WaitingEntry, *, seq: int = 1) -> EventEnvelope:
    return envelope(waitlist_joined_event(entry), seq=seq)


def waitlist_left(entry: WaitingEntry, *, seq: int = 2) -> EventEnvelope:
    return envelope(waitlist_left_event(entry, left_at=NOW), seq=seq)


def waitlist_closed(entry: WaitingEntry, *, seq: int = 2) -> EventEnvelope:
    return envelope(
        waitlist_closed_event(entry, reason=ExpiryReason.EVENT_STARTED, closed_at=NOW), seq=seq
    )
