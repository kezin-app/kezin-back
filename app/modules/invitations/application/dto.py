from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from app.common.contracts.event_facts import EventRefValue
from app.common.contracts.people import PersonRefValue
from app.modules.invitations.domain.enums import PrivateLinkStatus


@dataclass(frozen=True, slots=True)
class PrivateLinkDto:
    """The Organizer's view of the private link (invitations.yaml `InvitationPrivateLinkResponse`)."""

    private_link_id: UUID
    url: str
    status: PrivateLinkStatus
    expires_at: datetime | None
    max_uses: int | None
    uses_count: int
    valid_until: datetime
    created_at: datetime


@dataclass(frozen=True, slots=True)
class CreateLinkCommand:
    expires_at: datetime | None
    max_uses: int | None


@dataclass(frozen=True, slots=True)
class UpdateLinkCommand:
    """Only the fields named in `fields` change; a `None` value clears the limit."""

    expires_at: datetime | None
    max_uses: int | None
    fields: frozenset[str]


@dataclass(frozen=True, slots=True)
class PrivateLinkOpenDto:
    """What opening a private link shows (`InvitationPrivateLinkActivePreview`,
    `InvitationPrivateLinkCancelledPreview`, `InvitationPrivateLinkAccepted`).

    `state` is `active` (preview), `accepted` (redeem) or `cancelled`. Never an address,
    coordinates, Meeting Point or participant list; the preview carries no event id.
    """

    state: str
    title: str
    start_date: date | None = None
    start_at: datetime | None = None
    organizer_display_name: str | None = None
    event: EventRefValue | None = None
    already_member: bool = False


@dataclass(frozen=True, slots=True)
class SharePayloadDto:
    event_id: UUID
    link_kind: str
    has_link: bool
    url: str | None
    subject: str
    text: str
    can_manage_link: bool


@dataclass(frozen=True, slots=True)
class CandidateDto:
    person: PersonRefValue
    already_member: bool
    already_invited: bool


@dataclass(frozen=True, slots=True)
class CandidatePageDto:
    items: tuple[CandidateDto, ...]
    page: int
    limit: int
    total_items: int


@dataclass(frozen=True, slots=True)
class SendResultDto:
    """No per-recipient outcome by design (BRQ-07 A7, R9)."""

    remaining_today: int
    resets_at: datetime


@dataclass(frozen=True, slots=True)
class CooldownDto:
    cooldown_id: UUID
    decision_id: UUID
    source: str
    reason: str
    applied_at: datetime
    until: datetime
    appealable: bool


@dataclass(frozen=True, slots=True)
class QuotaDto:
    daily_limit: int
    sent_today: int
    remaining_today: int
    resets_at: datetime
    cooldown: CooldownDto | None


@dataclass(frozen=True, slots=True)
class ReceivedInvitationDto:
    invitation_id: UUID
    event: EventRefValue
    sender: PersonRefValue
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ReceivedPageDto:
    items: tuple[ReceivedInvitationDto, ...]
    page: int
    limit: int
    total_items: int
