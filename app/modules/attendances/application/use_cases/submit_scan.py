from collections.abc import Callable
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.clock import Clock, utc_now
from app.common.contracts.event_facts import EventFacts, EventReader
from app.common.contracts.event_membership import EventMembershipReader
from app.common.contracts.scanner_join import ScannerJoinRefused, ScannerJoinService
from app.common.events.outbox import EventOutbox
from app.common.idempotency.completion import IdempotencyCompletion
from app.common.idempotency.entities import StoredResponse
from app.modules.attendances.application.dto import (
    RecordInfoDto,
    ScanOutcomeDto,
    ScanResult,
    SubmitScanCommand,
)
from app.modules.attendances.application.operations.apply_attendance_record_operation import (
    RecordChange,
    RecordMethodCommand,
    apply_attendance_record,
)
from app.modules.attendances.domain.entities import AttendanceEventState, AttendanceRecord
from app.modules.attendances.domain.enums import AttendanceMethod, CorrectionActorKind
from app.modules.attendances.domain.exceptions import (
    AttendanceNotAvailableError,
    EventNotFoundError,
    OrganizerCannotScanError,
    QrCodeExpiredError,
    QrCodeInvalidError,
    QrCodeNotYetValidError,
    QrCodeOtherEventError,
    ScanJoinRefusedError,
)
from app.modules.attendances.domain.interfaces.integrations import QrTokenSigner
from app.modules.attendances.domain.interfaces.repositories import (
    AttendanceEventStateRepository,
    AttendanceRecordRepository,
    UnitOfWork,
)
from app.modules.attendances.domain.rules.qr_token import QrTokenVerdict, check_qr_token
from app.modules.attendances.domain.rules.scan_join_refusal import scan_join_refusal_code
from app.modules.attendances.domain.rules.windows import QrState, qr_state, qr_valid_from

# States in which anyone but the Organizer sees the event (events `NON_AUTHOR_VISIBLE_STATES`).
_VISIBLE_STATES = frozenset({"published", "completed", "cancelled"})
# Event states in which attendance runs (D-ATT-9); a `completed` event (end + 24 h) is past the
# QR window, so its scan answers QR_CODE_EXPIRED (D-ATT-16).
_ATTENDANCE_EVENT_STATES = frozenset({"published", "completed"})

SCAN_STATUS = 200

ScanBody = Callable[[ScanOutcomeDto], dict[str, Any]]


class SubmitScanUseCase:
    """`attendances_submit_scan` (BRQ-06 S1 steps 2-3, A1-A3, A5, A6, R1, R2, R4, R10, 4.9,
    AC1-AC4, AC12; BRQ-05 A13, R7, AC16), in the order of attendances-design.md "Order of a
    scan". The route's idempotency dependency already answered a completed key (step 1).

    2. One clock read; `EventReader.get_event`: missing, or not visible to the caller (draft,
       under review, hidden), is EVENT_NOT_FOUND; not published or completed, cancelled, or
       without a live attendance state is ATTENDANCE_NOT_AVAILABLE.
    3. The token against the path event and the state's `qr_key_version` (QR_CODE_INVALID,
       QR_CODE_OTHER_EVENT), then the window at server receipt (QR_CODE_NOT_YET_VALID with
       `retry_at`, QR_CODE_EXPIRED).
    4. The Organizer: ORGANIZER_CANNOT_SCAN.
    5. Lock the `attendance_event_states` row. A record that already has `qr`: already_recorded.
       A going participant: create the record with `qr` or merge `qr` into it (checked_in).
    6. Not a participant: without `join_and_check_in`, `ScannerJoinService.check` answers
       join_available (nothing written) or the refusal's code. With it, `join_and_confirm` on
       this session, then the record with `qr` (joined_and_checked_in); `ScannerJoinRefused`
       raises the refusal's code and the request's transaction rolls back whole.
    7. `attendances.record.created` for a new record, the idempotency response, one commit.

    Lock order: the state row, then participations' counter row (inside `join_and_confirm`).
    No location is read, logged or stored; the token is never logged.
    """

    def __init__(
        self,
        states: AttendanceEventStateRepository,
        records: AttendanceRecordRepository,
        events: EventReader,
        memberships: EventMembershipReader,
        scanner_join: ScannerJoinService,
        signer: QrTokenSigner,
        outbox: EventOutbox,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._states = states
        self._records = records
        self._events = events
        self._memberships = memberships
        self._scanner_join = scanner_join
        self._signer = signer
        self._outbox = outbox
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self,
        user_id: UUID,
        event_id: UUID,
        command: SubmitScanCommand,
        completion: IdempotencyCompletion,
        body: ScanBody,
    ) -> StoredResponse:
        now = self._clock()
        facts = await self._available_event(user_id, event_id)
        state = await self._states.get(event_id)
        if state is None or state.cancelled_at is not None:
            raise AttendanceNotAvailableError
        self._check_token(command.token, event_id, state, facts, now)
        if facts.organizer_id == user_id:
            raise OrganizerCannotScanError
        locked = await self._states.get(event_id, for_update=True)
        if locked is None or locked.cancelled_at is not None:
            raise AttendanceNotAvailableError
        outcome = await self._record_scan(user_id, event_id, command, now)
        stored = await completion.record(SCAN_STATUS, body(outcome))
        await self._unit_of_work.commit()
        return stored

    async def _available_event(self, user_id: UUID, event_id: UUID) -> EventFacts:
        facts = await self._events.get_event(event_id)
        if facts is None:
            raise EventNotFoundError
        if facts.organizer_id != user_id and facts.state not in _VISIBLE_STATES:
            raise EventNotFoundError
        if facts.state not in _ATTENDANCE_EVENT_STATES or facts.cancelled_at is not None:
            raise AttendanceNotAvailableError
        return facts

    def _check_token(
        self,
        token: str,
        event_id: UUID,
        state: AttendanceEventState,
        facts: EventFacts,
        now: datetime,
    ) -> None:
        verdict = check_qr_token(
            self._signer.read(token), event_id=event_id, key_version=state.qr_key_version
        )
        if verdict is QrTokenVerdict.INVALID:
            raise QrCodeInvalidError
        if verdict is QrTokenVerdict.OTHER_EVENT:
            raise QrCodeOtherEventError
        window = qr_state(now, start_at=facts.start_at, end_at=facts.end_at)
        if window is QrState.NOT_YET_VALID:
            raise QrCodeNotYetValidError(qr_valid_from(facts.start_at))
        if window is QrState.EXPIRED:
            raise QrCodeExpiredError

    async def _record_scan(
        self, user_id: UUID, event_id: UUID, command: SubmitScanCommand, now: datetime
    ) -> ScanOutcomeDto:
        existing = await self._records.get_active(event_id, user_id)
        if existing is not None and AttendanceMethod.QR in existing.methods:
            return _outcome(ScanResult.ALREADY_RECORDED, existing)
        if await self._memberships.is_joined(event_id, user_id):
            return await self._record_qr(user_id, event_id, ScanResult.CHECKED_IN, now)
        if not command.join_and_check_in:
            check = await self._scanner_join.check(event_id, user_id)
            if not check.eligible:
                raise ScanJoinRefusedError(scan_join_refusal_code(check.refusal))
            return ScanOutcomeDto(result=ScanResult.JOIN_AVAILABLE, record=None)
        try:
            await self._scanner_join.join_and_confirm(self._session, event_id, user_id)
        except ScannerJoinRefused as refused:
            raise ScanJoinRefusedError(scan_join_refusal_code(refused.refusal)) from refused
        return await self._record_qr(user_id, event_id, ScanResult.JOINED_AND_CHECKED_IN, now)

    async def _record_qr(
        self, user_id: UUID, event_id: UUID, result: ScanResult, now: datetime
    ) -> ScanOutcomeDto:
        applied = await apply_attendance_record(
            self._records,
            self._outbox,
            RecordMethodCommand(
                event_id=event_id,
                user_id=user_id,
                method=AttendanceMethod.QR,
                actor_id=user_id,
                actor_kind=CorrectionActorKind.PARTICIPANT,
            ),
            now,
        )
        if applied.change is RecordChange.UNCHANGED:
            return _outcome(ScanResult.ALREADY_RECORDED, applied.record)
        return _outcome(result, applied.record)


def _outcome(result: ScanResult, record: AttendanceRecord) -> ScanOutcomeDto:
    return ScanOutcomeDto(
        result=result,
        record=RecordInfoDto(methods=record.methods, recorded_at=record.created_at),
    )
