from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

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
