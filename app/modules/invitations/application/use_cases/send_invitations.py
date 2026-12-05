from collections.abc import Sequence
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.blocks import BlockReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.modules.invitations.application.dto import SendResultDto
from app.modules.invitations.application.operations.ensure_no_cooldown_operation import (
    ensure_no_cooldown,
)
from app.modules.invitations.application.operations.load_shareable_event_operation import (
    load_shareable_event,
)
from app.modules.invitations.domain.events import invitation_sent_event
from app.modules.invitations.domain.exceptions import InvitationDailyLimitReachedError
from app.modules.invitations.domain.interfaces.repositories import (
    InvitationCooldownRepository,
    InvitationRepository,
    NewInvitation,
    UnitOfWork,
)
from app.modules.invitations.domain.rules.daily_quota import (
    exceeds_limit,
    next_reset,
    remaining,
    sender_local_date,
)
from app.modules.invitations.domain.rules.link_limits import ensure_event_invitable


class SendInvitationsUseCase:
    """`invitations_send_invitations` (BRQ-07 S4 step 1, R1, R5, R8, A5, A6, A7, AC7, AC8, AC9;
    BRQ-10 N12; BRQ-11 R6, R7, S4).

    Order: event visible and invitable, no active cooldown, the sender's quota locked (advisory
    lock, before any insert), then the batch is reduced to new recipients (no self, member,
    earlier invitation, erased or unknown account). A reduced batch that does not fit in the
    remaining quota is refused whole with `retry_at`. Recipients who blocked the sender are stored
    undelivered and counted, so the quota reveals nothing; only delivered rows emit
    `invitations.invitation.sent`. The result carries no per-recipient outcome. One clock read.
    """

    def __init__(
        self,
        events: EventReader,
        membership: EventMembershipReader,
        people: PersonReader,
        accounts: AccountReader,
        blocks: BlockReader,
        invitations: InvitationRepository,
        cooldowns: InvitationCooldownRepository,
        outbox: EventOutbox,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._events = events
        self._membership = membership
        self._people = people
        self._accounts = accounts
        self._blocks = blocks
        self._invitations = invitations
        self._cooldowns = cooldowns
        self._outbox = outbox
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, sender_id: UUID, event_id: UUID, recipient_ids: Sequence[UUID]
    ) -> SendResultDto:
        now = self._clock()
        event = await load_shareable_event(self._events, self._membership, event_id, sender_id)
        ensure_event_invitable(event_state=event.state, event_start_at=event.start_at, now=now)
        await ensure_no_cooldown(self._cooldowns, sender_id, now)
        await self._invitations.lock_sender_quota(sender_id)
        local_date = sender_local_date(now)
        sent_today = await self._invitations.count_sent_on(sender_id, local_date)

        batch = await self._new_recipients(
            sender_id, event_id, event.organizer_id, list(dict.fromkeys(recipient_ids))
        )
        if exceeds_limit(sent_today=sent_today, batch_size=len(batch)):
            raise InvitationDailyLimitReachedError(next_reset(now))
        blockers = {
            blocker
            for blocker, _ in await self._blocks.has_blocked_batch(
                [(recipient, sender_id) for recipient in batch]
            )
        }
        stored = await self._invitations.insert_many(
            [
                NewInvitation(
                    event_id=event_id,
                    sender_id=sender_id,
                    recipient_id=recipient,
                    delivered=recipient not in blockers,
                    sender_local_date=local_date,
                    created_at=now,
                )
                for recipient in batch
            ]
        )
        for invitation in stored:
            if invitation.delivered:
                await self._outbox.emit(
                    invitation_sent_event(
                        invitation_id=invitation.id,
                        event_id=event_id,
                        sender_id=sender_id,
                        invitee_id=invitation.recipient_id,
                        sent_at=now,
                    )
                )
        await self._unit_of_work.commit()
        return SendResultDto(
            remaining_today=remaining(sent_today + len(stored)), resets_at=next_reset(now)
        )

    async def _new_recipients(
        self, sender_id: UUID, event_id: UUID, organizer_id: UUID, recipient_ids: list[UUID]
    ) -> list[UUID]:
        members = frozenset(await self._membership.list_joined_user_ids(event_id)) | {organizer_id}
        invited = await self._invitations.list_invited_recipient_ids(
            event_id=event_id, sender_id=sender_id, recipient_ids=recipient_ids
        )
        erased = await self._accounts.filter_erased(recipient_ids)
        known = await self._people.get_person_refs(recipient_ids)
        return [
            recipient
            for recipient in recipient_ids
            if recipient != sender_id
            and recipient not in members
            and recipient not in invited
            and recipient not in erased
            and recipient in known
        ]
