from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from app.common.contracts.event_facts import EventRefValue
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
