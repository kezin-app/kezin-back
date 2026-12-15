from datetime import datetime
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.blocks import BlockReader
from app.common.contracts.eligibility import ParticipantEligibilityReader
from app.common.contracts.event_facts import EventFacts, EventReader
from app.common.contracts.event_join_rights import EventJoinRightReader
from app.common.contracts.scanner_join import (
    ScannerJoinCheck,
    ScannerJoinRefusal,
    ScannerJoinRefused,
)
from app.common.events.outbox import EventOutbox
from app.modules.participations.application.operations.check_join_operation import (
    evaluate_join_check,
)
from app.modules.participations.application.operations.occupy_seat_operation import occupy_seat
from app.modules.participations.domain.entities import EventCounter, Participation
from app.modules.participations.domain.enums import (
    ConfirmationSource,
    JoinPath,
    ParticipationStatus,
)
from app.modules.participations.domain.events import confirmation_confirmed_event
from app.modules.participations.domain.interfaces.repositories import ParticipationRepository
from app.modules.participations.domain.rules.confirmation_window import confirmation_opens_at
from app.modules.participations.domain.rules.join_rules import PRIVATE
from app.modules.participations.domain.rules.scanner_join_rules import scanner_join_refusal


class ScannerJoinUseCase:
    """The scanner join behind `ScannerJoinService` (BRQ-05 A13, A9, R7, AC16; BRQ-06 A2).

    `check` is read-only. `join_and_confirm` runs on the caller's session and never commits: it
    locks the counter row, then the caller's latest participation row, re-checks the rules and
    writes a `going` participation (join path scanner) with a scanner confirmation, emitting
    `participation.joined` and `confirmation.confirmed`. It creates no request and no Waitlist
    entry and counts no private-link use (D-P3). A user who is already going gets the existing
    participation id and nothing is written. A pending request answers `APPROVAL_ONLY`; a user on
    the Waitlist answers `EVENT_FULL`, so a scan never skips the Waitlist's order.
    """

    def __init__(
        self,
        participations: ParticipationRepository,
        events: EventReader,
        eligibility: ParticipantEligibilityReader,
        blocks: BlockReader,
        join_rights: EventJoinRightReader,
        outbox: EventOutbox,
        clock: Clock = utc_now,
    ) -> None:
        self._participations = participations
        self._events = events
        self._eligibility = eligibility
        self._blocks = blocks
        self._join_rights = join_rights
        self._outbox = outbox
        self._clock = clock

    async def check(self, event_id: UUID, user_id: UUID) -> ScannerJoinCheck:
        now = self._clock()
        event = await self._events.get_event(event_id)
        if event is None:
            return _refused(ScannerJoinRefusal.RESTRICTION_NOT_MET)
        counter = await self._participations.get_counter(event_id)
        latest = (await self._participations.list_active_participations(user_id, [event_id])).get(
            event_id
        )
        if latest is not None and latest.status is ParticipationStatus.GOING:
            return ScannerJoinCheck(eligible=True, refusal=None)
        refusal = await self._refusal(event, counter, latest, user_id, now)
        if refusal is not None:
            return _refused(refusal)
        return ScannerJoinCheck(eligible=True, refusal=None)

    async def join_and_confirm(self, event_id: UUID, user_id: UUID) -> UUID:
        now = self._clock()
        event = await self._events.get_event(event_id)
        if event is None:
            raise ScannerJoinRefused(ScannerJoinRefusal.RESTRICTION_NOT_MET)
        counter = await self._participations.lock_counter(event_id)
        latest = await self._participations.lock_latest_participation(event_id, user_id)
        if latest is not None and latest.status is ParticipationStatus.GOING:
            return latest.id
        refusal = await self._refusal(event, counter, latest, user_id, now)
        if refusal is not None or counter is None:
            raise ScannerJoinRefused(refusal or ScannerJoinRefusal.RESTRICTION_NOT_MET)
        participation = await occupy_seat(
            self._participations, self._outbox, counter, user_id, JoinPath.SCANNER, now
        )
        confirmation = await self._participations.confirm_attendance(
            participation, source=ConfirmationSource.SCANNER, now=now
        )
        await self._outbox.emit(confirmation_confirmed_event(participation, confirmation))
        return participation.id

    async def _refusal(
        self,
        event: EventFacts,
        counter: EventCounter | None,
        latest: Participation | None,
        user_id: UUID,
        now: datetime,
    ) -> ScannerJoinRefusal | None:
        check = await evaluate_join_check(
            self._participations,
            self._eligibility,
            self._blocks,
            self._join_rights,
            event,
            counter,
            user_id,
            now,
        )
        refusal = scanner_join_refusal(check.verdict, private=event.type == PRIVATE)
        if refusal is not None:
            return refusal
        if latest is not None and latest.status is ParticipationStatus.PENDING:
            return ScannerJoinRefusal.APPROVAL_ONLY
        if event.event_id in await self._participations.list_waiting_entries_of_user(
            user_id, [event.event_id]
        ):
            return ScannerJoinRefusal.EVENT_FULL
        if counter is not None and now < confirmation_opens_at(counter.start_at):
            # The QR is valid from start - 1 h (BRQ-06 R2); a confirmation is stored only inside
            # [start - 24 h, start) (BRQ-05 R7), so an earlier scan cannot join.
            return ScannerJoinRefusal.RESTRICTION_NOT_MET
        return None


def _refused(refusal: ScannerJoinRefusal) -> ScannerJoinCheck:
    return ScannerJoinCheck(eligible=False, refusal=refusal)
