from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema

from app.common.localization.service import translate
from app.common.pagination.schemas import PaginationMeta
from app.common.responses.event_ref import EventRef
from app.common.responses.participation_status import ParticipationStatus
from app.common.responses.person_ref import PersonRef
from app.modules.participations.application.dto import (
    AdminParticipationItemDto,
    AdminParticipationPageDto,
    JoinRequestItemDto,
    JoinRequestPageDto,
    MemberPageDto,
    MyParticipationDto,
    OrganizerStatsDto,
    PromotionDto,
    ReleaseDto,
    RequestDecisionDto,
    RosterItemDto,
    RosterPageDto,
    WaitlistItemDto,
    WaitlistPageDto,
)
from app.modules.participations.domain.entities import Restriction
from app.modules.participations.domain.enums import (
    AdminParticipationKind,
    EndReason,
    RestrictionSource,
)
from app.modules.participations.domain.rules.reliability import RELIABILITY_THRESHOLD_PERCENT

# Contract schemas of participations.yaml; class names match the component names.


class ParticipationRelation(StrEnum):
    NONE = "none"
    PENDING = "pending"
    WAITLISTED = "waitlisted"
    GOING = "going"
    ORGANIZER = "organizer"


class ParticipationJoinMode(StrEnum):
    INSTANT = "instant"
    REQUEST = "request"


class ParticipationConfirmationStatus(StrEnum):
    NONE = "none"
    CONFIRMED = "confirmed"
    RESET = "reset"


class ParticipationConfirmationSource(StrEnum):
    USER = "user"
    SCANNER = "scanner"


class ParticipationRequestDecision(StrEnum):
    APPROVED = "approved"
    DECLINED = "declined"


class ParticipationExpiryReason(StrEnum):
    EVENT_STARTED = "event_started"
    EVENT_CANCELLED = "event_cancelled"


class ParticipationTimeWindow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    opens_at: datetime
    closes_at: datetime


class ParticipationJoinRequestInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requested_at: datetime
    decision: ParticipationRequestDecision | None
    decided_at: datetime | None
    expiry_reason: ParticipationExpiryReason | None


class ParticipationWaitlistInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    waitlist_entry_id: UUID
    position: int = Field(..., ge=1)
    joined_at: datetime


class ParticipationConfirmationInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ParticipationConfirmationStatus
    confirmed_at: datetime | None
    source: ParticipationConfirmationSource | None
    reset_at: datetime | None


class ParticipationRestrictionNotice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    restriction_id: UUID
    decision_id: UUID
    reason: str
    applied_at: datetime
    ends_at: datetime | None
    appealable: bool

    @classmethod
    def from_restriction(cls, restriction: Restriction) -> Self:
        if (
            restriction.source is RestrictionSource.AUTOMATED
            and restriction.metric_percent is not None
        ):
            reason = translate("reliability_restriction_reason_automated").format(
                percent=restriction.metric_percent, threshold=RELIABILITY_THRESHOLD_PERCENT
            )
        else:
            reason = translate("reliability_restriction_reason_moderator")
        return cls(
            restriction_id=restriction.id,
            decision_id=restriction.decision_id,
            reason=reason,
            applied_at=restriction.applied_at,
            ends_at=restriction.ends_at,
            appealable=True,  # the appeal is filed on decision_id through reports (BRQ-11 S4)
        )


class ParticipationMeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    relation: ParticipationRelation
    participation_id: UUID | None
    status: ParticipationStatus | None
    join_mode: ParticipationJoinMode
    join_request: ParticipationJoinRequestInfo | None
    waitlist: ParticipationWaitlistInfo | None
    confirmation: ParticipationConfirmationInfo | None
    confirmation_window: ParticipationTimeWindow
    leave_is_late_withdrawal: bool
    reliability_restriction: ParticipationRestrictionNotice | None

    @classmethod
    def from_dto(cls, dto: MyParticipationDto) -> Self:
        participation = dto.participation
        confirmation = dto.confirmation
        join_request = None
        if participation is not None and participation.requested_at is not None:
            join_request = ParticipationJoinRequestInfo(
                requested_at=participation.requested_at,
                decision=ParticipationRequestDecision(participation.decision)
                if participation.decision
                else None,
                decided_at=participation.decided_at,
                expiry_reason=ParticipationExpiryReason(participation.expiry_reason)
                if participation.expiry_reason
                else None,
            )
        confirmation_info = None
        if dto.relation.value == ParticipationRelation.GOING:
            confirmation_info = (
                ParticipationConfirmationInfo(
                    status=ParticipationConfirmationStatus.NONE,
                    confirmed_at=None,
                    source=None,
                    reset_at=None,
                )
                if confirmation is None
                else ParticipationConfirmationInfo(
                    status=ParticipationConfirmationStatus(confirmation.status),
                    confirmed_at=confirmation.confirmed_at,
                    source=ParticipationConfirmationSource(confirmation.source),
                    reset_at=confirmation.reset_at,
                )
            )
        return cls(
            event_id=dto.event_id,
            relation=ParticipationRelation(dto.relation),
            participation_id=None if participation is None else participation.id,
            status=None if participation is None else ParticipationStatus(participation.status),
            join_mode=ParticipationJoinMode(dto.join_mode),
            join_request=join_request,
            waitlist=None
            if dto.waitlist is None
            else ParticipationWaitlistInfo(
                waitlist_entry_id=dto.waitlist.waitlist_entry_id,
                position=dto.waitlist.position,
                joined_at=dto.waitlist.joined_at,
            ),
            confirmation=confirmation_info,
            confirmation_window=ParticipationTimeWindow(
                opens_at=dto.confirmation_opens_at, closes_at=dto.confirmation_closes_at
            ),
            leave_is_late_withdrawal=dto.leave_is_late_withdrawal,
            reliability_restriction=None
            if dto.restriction is None
            else ParticipationRestrictionNotice.from_restriction(dto.restriction),
        )


class ParticipationDecisionOutcome(StrEnum):
    GOING = "going"
    WAITLISTED = "waitlisted"
    DECLINED = "declined"


class ParticipationJoinRequestItem(BaseModel):
    """A pending join request; never says whether the requester is restricted (BRQ-02 R4)."""

    model_config = ConfigDict(extra="forbid")

    participation_id: UUID
    person: PersonRef
    requested_at: datetime

    @classmethod
    def from_dto(cls, dto: JoinRequestItemDto) -> Self:
        return cls(
            participation_id=dto.participation_id,
            person=PersonRef.from_value(dto.person),
            requested_at=dto.requested_at,
        )


class ParticipationJoinRequestPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ParticipationJoinRequestItem]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: JoinRequestPageDto) -> Self:
        return cls(
            items=[ParticipationJoinRequestItem.from_dto(item) for item in dto.items],
            pagination=dto.pagination,
        )


class ParticipationWaitlistItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    waitlist_entry_id: UUID
    position: int = Field(..., ge=1)
    person: PersonRef
    joined_at: datetime
    is_priority: bool

    @classmethod
    def from_dto(cls, dto: WaitlistItemDto) -> Self:
        return cls(
            waitlist_entry_id=dto.waitlist_entry_id,
            position=dto.position,
            person=PersonRef.from_value(dto.person),
            joined_at=dto.joined_at,
            is_priority=dto.is_priority,
        )


class ParticipationWaitlistPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ParticipationWaitlistItem]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: WaitlistPageDto) -> Self:
        return cls(
            items=[ParticipationWaitlistItem.from_dto(item) for item in dto.items],
            pagination=dto.pagination,
        )


class ParticipationRequestDecisionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    participation_id: UUID
    outcome: ParticipationDecisionOutcome
    waitlist_position: int | None = Field(..., ge=1)

    @classmethod
    def from_dto(cls, dto: RequestDecisionDto) -> Self:
        return cls(
            participation_id=dto.participation_id,
            outcome=ParticipationDecisionOutcome(dto.outcome.value),
            waitlist_position=dto.waitlist_position,
        )


class ParticipationPromotionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    participation_id: UUID
    person: PersonRef

    @classmethod
    def from_dto(cls, dto: PromotionDto) -> Self:
        return cls(participation_id=dto.participation_id, person=PersonRef.from_value(dto.person))


class ParticipationMemberItem(BaseModel):
    """Display name and avatar only (BRQ-05 R11)."""

    model_config = ConfigDict(extra="forbid")

    person: PersonRef
    is_organizer: bool


class ParticipationMemberPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ParticipationMemberItem]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: MemberPageDto) -> Self:
        return cls(
            items=[
                ParticipationMemberItem(
                    person=PersonRef.from_value(item.person), is_organizer=item.is_organizer
                )
                for item in dto.items
            ],
            pagination=dto.pagination,
        )


class ParticipationRosterItem(BaseModel):
    """No reliability, late withdrawal or join time (BRQ-02 R1, BRQ-05 R9, R11)."""

    model_config = ConfigDict(extra="forbid")

    participation_id: UUID
    person: PersonRef
    confirmation_status: ParticipationConfirmationStatus

    @classmethod
    def from_dto(cls, dto: RosterItemDto) -> Self:
        return cls(
            participation_id=dto.participation_id,
            person=PersonRef.from_value(dto.person),
            confirmation_status=ParticipationConfirmationStatus.NONE
            if dto.confirmation_status is None
            else ParticipationConfirmationStatus(dto.confirmation_status.value),
        )


class ParticipationRosterPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ParticipationRosterItem]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: RosterPageDto) -> Self:
        return cls(
            items=[ParticipationRosterItem.from_dto(item) for item in dto.items],
            pagination=dto.pagination,
        )


class ParticipationOrganizerStatsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capacity: int = Field(..., ge=2)
    participant_seats: int = Field(..., ge=0)
    going_count: int = Field(..., ge=0)
    seats_left: int = Field(..., ge=0)
    confirmed_count: int = Field(..., ge=0)
    unconfirmed_count: int = Field(..., ge=0)
    pending_request_count: int = Field(..., ge=0)
    waitlist_count: int = Field(..., ge=0)
    confirmation_window: ParticipationTimeWindow
    release_unconfirmed_from: datetime

    @classmethod
    def from_dto(cls, dto: OrganizerStatsDto) -> Self:
        return cls(
            capacity=dto.capacity,
            participant_seats=dto.participant_seats,
            going_count=dto.going_count,
            seats_left=dto.seats_left,
            confirmed_count=dto.confirmed_count,
            unconfirmed_count=dto.unconfirmed_count,
            pending_request_count=dto.pending_request_count,
            waitlist_count=dto.waitlist_count,
            confirmation_window=ParticipationTimeWindow(
                opens_at=dto.confirmation_opens_at, closes_at=dto.confirmation_closes_at
            ),
            release_unconfirmed_from=dto.release_unconfirmed_from,
        )


class ParticipationReleaseResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    released_count: int = Field(..., ge=0)
    promoted_count: int = Field(..., ge=0)

    @classmethod
    def from_dto(cls, dto: ReleaseDto) -> Self:
        return cls(released_count=dto.released_count, promoted_count=dto.promoted_count)


class AdminParticipationStatus(StrEnum):
    """Participation status for kind `participation`, Waitlist entry status for kind
    `waitlist_entry` (participations.admin.yaml)."""

    GOING = "going"
    PENDING = "pending"
    DECLINED = "declined"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    LEFT = "left"
    WAITING = "waiting"
    PROMOTED = "promoted"
    CLOSED = "closed"


class AdminParticipationJoinPath(StrEnum):
    OPEN = "open"
    APPROVAL = "approval"
    SCANNER = "scanner"
    WAITLIST_PROMOTION = "waitlist_promotion"
    ORGANIZER_PROMOTION = "organizer_promotion"


class AdminParticipationEndReason(StrEnum):
    SELF = "self"
    RELEASED = "released"
    REMOVED_BY_MODERATION = "removed_by_moderation"
    ACCOUNT_CLOSED = "account_closed"


def _admin_end_reason(reason: EndReason | None) -> AdminParticipationEndReason | None:
    """The stored `blocked` (BRQ-11 A9) is not in the admin contract enum: the Organizer ended
    the participation, so staff see `released` (Decision D3 of story 15-12)."""
    if reason is None:
        return None
    if reason is EndReason.BLOCKED:
        return AdminParticipationEndReason.RELEASED
    return AdminParticipationEndReason(reason.value)


class AdminParticipationItem(BaseModel):
    """Staff-only row: `late_withdrawal` and `via_reliability_restriction` never appear in a
    `/v1` app schema (BRQ-02 R1, R4; BRQ-05 R9)."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    kind: AdminParticipationKind
    event: EventRef
    status: AdminParticipationStatus
    # Inline nullable enums, as in participations.admin.yaml (`type: [string, 'null']`).
    join_path: Annotated[
        AdminParticipationJoinPath | None,
        WithJsonSchema(
            {
                "type": ["string", "null"],
                "enum": [*(path.value for path in AdminParticipationJoinPath), None],
            }
        ),
    ]
    confirmed: bool | None
    late_withdrawal: bool
    via_reliability_restriction: bool
    end_reason: Annotated[
        AdminParticipationEndReason | None,
        WithJsonSchema(
            {
                "type": ["string", "null"],
                "enum": [*(reason.value for reason in AdminParticipationEndReason), None],
            }
        ),
    ]
    created_at: datetime
    joined_at: datetime | None
    left_at: datetime | None

    @classmethod
    def from_dto(cls, dto: AdminParticipationItemDto) -> Self:
        row = dto.row
        return cls(
            id=row.id,
            kind=row.kind,
            event=EventRef.from_value(dto.event),
            status=AdminParticipationStatus(row.status),
            join_path=AdminParticipationJoinPath(row.join_path.value) if row.join_path else None,
            confirmed=row.confirmed,
            late_withdrawal=row.late_withdrawal,
            via_reliability_restriction=row.via_reliability_restriction,
            end_reason=_admin_end_reason(row.end_reason),
            created_at=row.created_at,
            joined_at=row.joined_at,
            left_at=row.left_at,
        )


class AdminParticipationPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AdminParticipationItem]
    pagination: PaginationMeta

    @classmethod
    def from_dto(cls, dto: AdminParticipationPageDto) -> Self:
        return cls(
            items=[AdminParticipationItem.from_dto(item) for item in dto.items],
            pagination=dto.pagination,
        )
