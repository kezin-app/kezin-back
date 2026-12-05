from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol
from uuid import UUID

from app.modules.invitations.domain.entities import Invitation, InvitationCooldown, PrivateLink
from app.modules.invitations.domain.enums import ExpiredReason, PrivateLinkStatus


@dataclass(frozen=True, slots=True)
class NewInvitation:
    event_id: UUID
    sender_id: UUID
    recipient_id: UUID
    delivered: bool
    sender_local_date: date
    created_at: datetime


class UnitOfWork(Protocol):
    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...


class PrivateLinkRepository(Protocol):
    async def get(self, link_id: UUID, *, for_update: bool = False) -> PrivateLink | None: ...

    async def record_redemption(
        self, *, link_id: UUID, user_id: UUID, event_id: UUID, now: datetime
    ) -> None:
        """One redemption per user and link; a second one changes nothing."""
        ...

    async def delete_redemptions_of_user(self, user_id: UUID) -> int: ...

    async def get_redeemed_active_link(self, event_id: UUID, user_id: UUID) -> PrivateLink | None:
        """The event's active link when the user redeemed it."""
        ...

    async def is_use_counted(self, link_id: UUID, user_id: UUID) -> bool | None:
        """Whether the user's redemption of the link already counted a use; None when the user has
        no redemption of it."""
        ...

    async def count_use(self, link_id: UUID, user_id: UUID, *, now: datetime) -> PrivateLink:
        """Sets `join_counted_at` and adds one use; the link becomes `expired` (`max_uses`) at the
        last use. Returns the updated link."""
        ...

    async def get_active_by_event(
        self, event_id: UUID, *, for_update: bool = False
    ) -> PrivateLink | None:
        """The event's active link; `for_update` locks the row (the partial unique index is the
        last guard against two active links)."""
        ...

    async def create(
        self,
        *,
        event_id: UUID,
        created_by: UUID,
        expires_at: datetime | None,
        max_uses: int | None,
        now: datetime,
    ) -> PrivateLink:
        """Inserts an active link; raises `PrivateLinkAlreadyActiveError` when one exists."""
        ...

    async def update_limits(
        self, link_id: UUID, *, expires_at: datetime | None, max_uses: int | None
    ) -> PrivateLink: ...

    async def end(
        self,
        link_id: UUID,
        *,
        status: PrivateLinkStatus,
        ended_at: datetime,
        expired_reason: ExpiredReason | None = None,
        replaced_by_id: UUID | None = None,
    ) -> None: ...


class InvitationRepository(Protocol):
    async def list_invited_recipient_ids(
        self, *, event_id: UUID, sender_id: UUID, recipient_ids: Collection[UUID]
    ) -> frozenset[UUID]:
        """Of `recipient_ids`, those the sender already invited to the event."""
        ...

    async def has_active_invitation(self, event_id: UUID, user_id: UUID) -> bool:
        """A delivered invitation in status `sent` to the user for the event."""
        ...

    async def get(self, invitation_id: UUID) -> Invitation | None: ...

    async def mark_reported(
        self, invitation_id: UUID, *, case_id: UUID, decided_at: datetime
    ) -> bool:
        """Status `reported` with the reports case; False when the invitation is missing or
        already reported (the first case wins)."""
        ...

    async def count_sent(self, sender_id: UUID, *, since: datetime | None) -> int:
        """Rows the sender created, delivered or not, optionally since a time."""
        ...

    async def count_reported(self, sender_id: UUID, *, since: datetime) -> int:
        """Rows of the sender in status `reported` decided since a time."""
        ...

    async def delete_of_user(self, user_id: UUID, *, except_ids: Collection[UUID]) -> int:
        """Deletes the invitations the user sent or received, except the held ids."""
        ...

    async def delete_by_ids(self, invitation_ids: Collection[UUID]) -> int: ...

    async def mark_undelivered(self, *, sender_id: UUID, recipient_id: UUID) -> int:
        """Pending (`sent`) invitations from the sender to the recipient become undelivered."""
        ...

    async def lock_sender_quota(self, sender_id: UUID) -> None:
        """Serializes the sender's batches until the transaction ends (advisory lock)."""
        ...

    async def count_sent_on(self, sender_id: UUID, local_date: date) -> int:
        """Rows of the sender for the Almaty day, delivered or not (both count)."""
        ...

    async def insert_many(self, invitations: Sequence[NewInvitation]) -> Sequence[Invitation]: ...

    async def list_active_received(self, recipient_id: UUID) -> Sequence[Invitation]:
        """Delivered invitations in status `sent` addressed to the user (reported, declined and
        accepted ones never show)."""
        ...

    async def get_received(self, invitation_id: UUID, recipient_id: UUID) -> Invitation | None:
        """The invitation when it is the user's and delivered, else None."""
        ...

    async def mark_declined(self, invitation_id: UUID, decided_at: datetime) -> None: ...

    async def accept_sent(self, *, event_id: UUID, recipient_id: UUID, decided_at: datetime) -> int:
        """Every `sent` invitation of (event, recipient) becomes `accepted`; returns the count."""
        ...


class InvitationCooldownRepository(Protocol):
    async def get_latest_active(self, user_id: UUID, now: datetime) -> InvitationCooldown | None:
        """The active cooldown row with the latest `until` that is still in the future."""
        ...

    async def create_if_absent(
        self,
        *,
        user_id: UUID,
        source: str,
        decision_id: UUID,
        applied_at: datetime,
        until: datetime,
        case_id: UUID | None,
    ) -> InvitationCooldown | None:
        """Inserts the projection row; None when the decision already has one (a redelivery or an
        `applied` event that arrives after its end)."""
        ...

    async def end_by_decision(
        self, decision_id: UUID, *, lift_reason: str, ended_at: datetime
    ) -> InvitationCooldown | None:
        """Ends the active row of the decision; None when it has none or is already ended."""
        ...
