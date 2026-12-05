from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from app.common.contracts.people import PersonRefValue
from app.common.pagination.schemas import PaginationMeta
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


class DecisionOutcome(StrEnum):
    GOING = "going"
    WAITLISTED = "waitlisted"
    DECLINED = "declined"


@dataclass(frozen=True)
class JoinRequestItemDto:
    participation_id: UUID
    person: PersonRefValue
    requested_at: datetime


@dataclass(frozen=True)
class JoinRequestPageDto:
    items: tuple[JoinRequestItemDto, ...]
    pagination: PaginationMeta


@dataclass(frozen=True)
class WaitlistItemDto:
    waitlist_entry_id: UUID
    position: int
    person: PersonRefValue
    joined_at: datetime
    is_priority: bool


@dataclass(frozen=True)
class WaitlistPageDto:
    items: tuple[WaitlistItemDto, ...]
    pagination: PaginationMeta


@dataclass(frozen=True)
class RequestDecisionDto:
    participation_id: UUID
    outcome: DecisionOutcome
    waitlist_position: int | None


@dataclass(frozen=True)
class PromotionDto:
    participation_id: UUID
    person: PersonRefValue
