"""Events participations emits through the platform outbox (`_events.md`); registered in
`app/core/dependencies.py`. The builders arrive with the stories that emit each event.

The names consumers already subscribe to keep the constants of the consumed-event placeholder
`app/common/contracts/participations_events.py` (events, invitations, requests).
"""

from datetime import datetime
from typing import Final
from uuid import UUID

from app.common.contracts.participations_events import (
    JOIN_REQUEST_APPROVED,
    JOIN_REQUEST_APPROVED_VERSION,
    JOIN_REQUEST_CANCELLED,
    JOIN_REQUEST_CREATED,
    JOIN_REQUEST_DECLINED,
    JOIN_REQUEST_EXPIRED,
    PARTICIPATION_ENDED,
    PARTICIPATION_ENDED_VERSION,
    PARTICIPATION_JOINED,
    PARTICIPATION_JOINED_VERSION,
    WAITLIST_CLOSED,
    WAITLIST_CLOSED_VERSION,
    WAITLIST_PROMOTED,
    WAITLIST_PROMOTED_VERSION,
)
from app.common.events.envelope import DomainEvent, EventDefinition
from app.common.events.jobs import JobRequest
from app.modules.participations.domain.entities import (
    Confirmation,
    Participation,
    Restriction,
    WaitingEntry,
)
from app.modules.participations.domain.enums import ExpiryReason, JoinPath, LiftReason

WAITLIST_JOINED: Final = "participations.waitlist.joined"
WAITLIST_LEFT: Final = "participations.waitlist.left"
CONFIRMATION_CONFIRMED: Final = "participations.confirmation.confirmed"
CONFIRMATION_RESET: Final = "participations.confirmation.reset"
RESTRICTION_APPLIED: Final = "participations.restriction.applied"
RESTRICTION_LIFTED: Final = "participations.restriction.lifted"
EVENT_START_SNAPSHOTTED: Final = "participations.event.start_snapshotted"

# Job requested through the outbox by every use case that frees a seat (`participations.md` §7).
PROMOTE_WAITLIST_JOB_NAME: Final = "participations.promote_waitlist"
# Requested only by `apply_event_terms`, scheduled at the event start; the sweep is its safety net.
PROCESS_EVENT_START_JOB_NAME: Final = "participations.process_event_start"
SWEEP_EVENT_STARTS_JOB_NAME: Final = "participations.sweep_event_starts"
# Requested by the consumers of the attendances evaluation events, one per sampled user.
RECALCULATE_RELIABILITY_JOB_NAME: Final = "participations.recalculate_reliability"


def process_event_start_request(event_id: UUID, start_at: datetime) -> JobRequest:
    """The start job at `start_at`. The lock names the start, so a moved start queues a new run
    and the run of the old start is a no-op at fire time (`participations.md` §7)."""
    return JobRequest(
        job_name=PROCESS_EVENT_START_JOB_NAME,
        args={"event_id": event_id, "start_at": start_at},
        schedule_at=start_at,
        queueing_lock=f"{PROCESS_EVENT_START_JOB_NAME}:{event_id}:{start_at.isoformat()}",
    )


def recalculate_reliability_request(user_id: UUID) -> JobRequest:
    """The recalculation of one user; the run recomputes from the current samples, so a second
    request while one is queued is dropped (`participations.md` §7)."""
    return JobRequest(
        job_name=RECALCULATE_RELIABILITY_JOB_NAME,
        args={"user_id": user_id},
        queueing_lock=f"{RECALCULATE_RELIABILITY_JOB_NAME}:{user_id}",
    )


RESTRICTION_APPLIED_VERSION: Final = 2
RESTRICTION_LIFTED_VERSION: Final = 2

PARTICIPATIONS_EVENTS: Final = (
    EventDefinition(JOIN_REQUEST_CREATED, 1),
    EventDefinition(JOIN_REQUEST_APPROVED, JOIN_REQUEST_APPROVED_VERSION),
    EventDefinition(JOIN_REQUEST_DECLINED, 1),
    EventDefinition(JOIN_REQUEST_CANCELLED, 1),
    EventDefinition(JOIN_REQUEST_EXPIRED, 1),
    EventDefinition(PARTICIPATION_JOINED, PARTICIPATION_JOINED_VERSION),
    EventDefinition(PARTICIPATION_ENDED, PARTICIPATION_ENDED_VERSION),
    EventDefinition(WAITLIST_JOINED, 1),
    EventDefinition(WAITLIST_LEFT, 1),
    EventDefinition(WAITLIST_PROMOTED, WAITLIST_PROMOTED_VERSION),
    EventDefinition(WAITLIST_CLOSED, WAITLIST_CLOSED_VERSION),
    EventDefinition(CONFIRMATION_CONFIRMED, 1),
    EventDefinition(CONFIRMATION_RESET, 1),
    EventDefinition(RESTRICTION_APPLIED, RESTRICTION_APPLIED_VERSION),
    EventDefinition(RESTRICTION_LIFTED, RESTRICTION_LIFTED_VERSION),
    EventDefinition(EVENT_START_SNAPSHOTTED, 1),
)


# `participation.joined` names the path with the words of `_events.md`.
_JOINED_PATH = {
    JoinPath.OPEN: "direct",
    JoinPath.APPROVAL: "approved",
    JoinPath.WAITLIST_PROMOTION: "promoted",
    JoinPath.ORGANIZER_PROMOTION: "promoted",
    JoinPath.SCANNER: "scanner",
}


def participation_joined_event(
    participation: Participation, *, joined_at: datetime, event_start_at: datetime
) -> DomainEvent:
    return DomainEvent(
        name=PARTICIPATION_JOINED,
        version=PARTICIPATION_JOINED_VERSION,
        aggregate_id=participation.id,
        payload={
            "participation_id": participation.id,
            "event_id": participation.event_id,
            "user_id": participation.user_id,
            "join_path": _JOINED_PATH[participation.join_path],
            "joined_at": joined_at,
            "event_start_at": event_start_at,
        },
    )


def join_request_created_event(
    request: Participation, *, event_title: str, organizer_id: UUID, created_at: datetime
) -> DomainEvent:
    return DomainEvent(
        name=JOIN_REQUEST_CREATED,
        aggregate_id=request.id,
        payload={
            "request_id": request.id,
            "event_id": request.event_id,
            "event_title": event_title,
            "requester_id": request.user_id,
            "organizer_id": organizer_id,
            "created_at": created_at,
        },
    )


def join_request_cancelled_event(request: Participation, *, cancelled_at: datetime) -> DomainEvent:
    return DomainEvent(
        name=JOIN_REQUEST_CANCELLED,
        aggregate_id=request.id,
        payload={
            "request_id": request.id,
            "event_id": request.event_id,
            "requester_id": request.user_id,
            "cancelled_at": cancelled_at,
        },
    )


def join_request_approved_event(
    request: Participation,
    *,
    outcome: str,
    waitlist_entry_id: UUID | None,
    decided_at: datetime,
) -> DomainEvent:
    """`outcome` is `going` or `waitlisted`; approve-while-full emits only this event
    (Q-PARTICIPATIONS-4, adversary F12), with the priority entry and no participation yet."""
    return DomainEvent(
        name=JOIN_REQUEST_APPROVED,
        version=JOIN_REQUEST_APPROVED_VERSION,
        aggregate_id=request.id,
        payload={
            "request_id": request.id,
            "event_id": request.event_id,
            "requester_id": request.user_id,
            "participation_id": request.id if outcome == "going" else None,
            "waitlist_entry_id": waitlist_entry_id,
            "outcome": outcome,
            "decided_at": decided_at,
        },
    )


def join_request_declined_event(request: Participation, *, decided_at: datetime) -> DomainEvent:
    return DomainEvent(
        name=JOIN_REQUEST_DECLINED,
        aggregate_id=request.id,
        payload={
            "request_id": request.id,
            "event_id": request.event_id,
            "requester_id": request.user_id,
            "decided_at": decided_at,
        },
    )


def participation_ended_event(
    participation: Participation,
    *,
    was_confirmed: bool,
    after_organizer_change: bool,
    ended_at: datetime,
) -> DomainEvent:
    return DomainEvent(
        name=PARTICIPATION_ENDED,
        version=PARTICIPATION_ENDED_VERSION,
        aggregate_id=participation.id,
        payload={
            "participation_id": participation.id,
            "event_id": participation.event_id,
            "user_id": participation.user_id,
            "end_reason": participation.end_reason,
            "was_confirmed": was_confirmed,
            "after_organizer_change": after_organizer_change,
            "ended_at": ended_at,
        },
    )


def waitlist_joined_event(entry: WaitingEntry) -> DomainEvent:
    return DomainEvent(
        name=WAITLIST_JOINED,
        aggregate_id=entry.id,
        payload={
            "waitlist_entry_id": entry.id,
            "event_id": entry.event_id,
            "user_id": entry.user_id,
            "created_at": entry.created_at,
        },
    )


def waitlist_left_event(entry: WaitingEntry, *, left_at: datetime) -> DomainEvent:
    return DomainEvent(
        name=WAITLIST_LEFT,
        aggregate_id=entry.id,
        payload={
            "waitlist_entry_id": entry.id,
            "event_id": entry.event_id,
            "user_id": entry.user_id,
            "left_at": left_at,
        },
    )


def waitlist_promoted_event(
    entry: WaitingEntry,
    participation: Participation,
    *,
    promoted_at: datetime,
    confirm_by: datetime,
) -> DomainEvent:
    return DomainEvent(
        name=WAITLIST_PROMOTED,
        version=WAITLIST_PROMOTED_VERSION,
        aggregate_id=entry.id,
        payload={
            "participation_id": participation.id,
            "waitlist_entry_id": entry.id,
            # Set for a request approved while full (Q-PARTICIPATIONS-4); requests maps it.
            "request_id": entry.participation_id,
            "event_id": entry.event_id,
            "user_id": entry.user_id,
            "promoted_at": promoted_at,
            "confirm_by": confirm_by,
        },
    )


def confirmation_confirmed_event(
    participation: Participation, confirmation: Confirmation
) -> DomainEvent:
    return DomainEvent(
        name=CONFIRMATION_CONFIRMED,
        aggregate_id=participation.id,
        payload={
            "event_id": participation.event_id,
            "user_id": participation.user_id,
            "source": confirmation.source,
            "confirmed_at": confirmation.confirmed_at,
        },
    )


def join_request_expired_event(
    request: Participation, *, reason: ExpiryReason, expired_at: datetime
) -> DomainEvent:
    return DomainEvent(
        name=JOIN_REQUEST_EXPIRED,
        aggregate_id=request.id,
        payload={
            "request_id": request.id,
            "event_id": request.event_id,
            "requester_id": request.user_id,
            "reason": reason.value,
            "expired_at": expired_at,
        },
    )


def waitlist_closed_event(
    entry: WaitingEntry, *, reason: ExpiryReason, closed_at: datetime
) -> DomainEvent:
    """`request_id` is set for the priority entry of a request approved while full
    (Q-PARTICIPATIONS-4); requests maps it to `expired`."""
    return DomainEvent(
        name=WAITLIST_CLOSED,
        version=WAITLIST_CLOSED_VERSION,
        aggregate_id=entry.id,
        payload={
            "waitlist_entry_id": entry.id,
            "request_id": entry.participation_id,
            "event_id": entry.event_id,
            "user_id": entry.user_id,
            "reason": reason.value,
            "closed_at": closed_at,
        },
    )


def confirmation_reset_event(
    event_id: UUID, user_ids: tuple[UUID, ...], *, reset_at: datetime
) -> DomainEvent:
    return DomainEvent(
        name=CONFIRMATION_RESET,
        aggregate_id=event_id,
        payload={"event_id": event_id, "user_ids": list(user_ids), "reset_at": reset_at},
    )


def event_start_snapshotted_event(
    event_id: UUID,
    *,
    going_count: int,
    confirmed_count: int,
    capacity: int,
    snapshotted_at: datetime,
) -> DomainEvent:
    return DomainEvent(
        name=EVENT_START_SNAPSHOTTED,
        aggregate_id=event_id,
        payload={
            "event_id": event_id,
            "going_count": going_count,
            "confirmed_count": confirmed_count,
            "capacity": capacity,
            "snapshotted_at": snapshotted_at,
        },
    )


def restriction_applied_event(restriction: Restriction) -> DomainEvent:
    """Informational: the projection row created from a reports event (AD-17)."""
    return DomainEvent(
        name=RESTRICTION_APPLIED,
        version=RESTRICTION_APPLIED_VERSION,
        aggregate_id=restriction.id,
        payload={
            "restriction_id": restriction.id,
            "decision_id": restriction.decision_id,
            "user_id": restriction.user_id,
            "source": restriction.source.value,
            "applied_at": restriction.applied_at,
            "ends_at": restriction.ends_at,
        },
    )


def restriction_lifted_event(
    restriction: Restriction, *, lift_reason: LiftReason, lifted_at: datetime
) -> DomainEvent:
    """Informational: the projection row ended from a reports event; the reason is copied."""
    return DomainEvent(
        name=RESTRICTION_LIFTED,
        version=RESTRICTION_LIFTED_VERSION,
        aggregate_id=restriction.id,
        payload={
            "restriction_id": restriction.id,
            "decision_id": restriction.decision_id,
            "user_id": restriction.user_id,
            "lift_reason": lift_reason.value,
            "lifted_at": lifted_at,
        },
    )
