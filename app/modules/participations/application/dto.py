from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from app.modules.participations.domain.entities import Confirmation, Participation, Restriction
from app.modules.participations.domain.rules.join_rules import JoinMode


class Relation(StrEnum):
    NONE = "none"
    PENDING = "pending"
    WAITLISTED = "waitlisted"
    GOING = "going"
    ORGANIZER = "organizer"


@dataclass(frozen=True)
class WaitlistPlaceDto:
    waitlist_entry_id: UUID
    position: int
    joined_at: datetime


@dataclass(frozen=True)
class MyParticipationDto:
    event_id: UUID
    relation: Relation
    participation: Participation | None  # the caller's latest record on the event
    join_mode: JoinMode
    waitlist: WaitlistPlaceDto | None
    confirmation: Confirmation | None  # only while going
    confirmation_opens_at: datetime
    confirmation_closes_at: datetime
    leave_is_late_withdrawal: bool
    restriction: Restriction | None
