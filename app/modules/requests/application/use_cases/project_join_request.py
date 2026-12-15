from datetime import datetime
from uuid import UUID

from app.common.contracts.accounts import AccountReader
from app.common.contracts.event_facts import EventReader
from app.modules.requests.application.dto import SourceEventDto
from app.modules.requests.application.operations.apply_source_event_operation import (
    apply_source_event,
)
from app.modules.requests.domain.entities import Request
from app.modules.requests.domain.enums import RequestStatus, RequestType, StatusDetail, SubjectKind
from app.modules.requests.domain.interfaces.repositories import RequestProjectionRepository

DECLINED_REASON = "declined_by_organizer"


class ProjectJoinRequestUseCase:
    """The join request rows from the participations events (BRQ-05 S2.1-S2.3, R15, A5, A7, AC2,
    AC15; requests.md §3, §6.2). `created` inserts `pending`; `approved` with outcome `going` moves
    to `approved`, with `waitlisted` to `approved_waitlisted` (still active); `declined`,
    `cancelled` and `expired` end it; `waitlist.promoted` and `waitlist.closed` act only on an
    `approved_waitlisted` row and are guarded by the state machine (their seq belongs to the
    waitlist entry). An event for a request with no row creates it (R4). Events of an erased user
    are dropped first (AD-4)."""

    def __init__(
        self,
        projection: RequestProjectionRepository,
        accounts: AccountReader,
        events: EventReader,
    ) -> None:
        self._projection = projection
        self._accounts = accounts
        self._events = events

    async def apply(
        self,
        source: SourceEventDto,
        *,
        request_id: UUID,
        user_id: UUID,
        event_id: UUID,
        detail: StatusDetail,
        at: datetime,
        event_title: str | None = None,
        reason: str | None = None,
        by_waitlist_event: bool = False,
    ) -> None:
        if await self._accounts.filter_erased([user_id]):
            return
        if by_waitlist_event:
            row = await self._projection.get_for_update(request_id)
            if row is None or row.status_detail is not StatusDetail.APPROVED_WAITLISTED:
                return
        title = event_title or await self._title(event_id)
        note = DECLINED_REASON if detail is StatusDetail.DECLINED else reason
        await apply_source_event(
            self._projection,
            template=Request(
                id=request_id,
                user_id=user_id,
                type=RequestType.JOIN_REQUEST,
                status=RequestStatus.UNDER_REVIEW,
                status_detail=detail,
                subject_kind=SubjectKind.EVENT,
                subject_event_id=event_id,
                subject_event_title=title,
                case_number=None,
                report_target_type=None,
                report_category=None,
                deadline_at=None,
                reason_code=note,
                reply_outcome=None,
                appeal_until=None,
                link_expires_at=None,
                join_request_id=request_id,
                case_id=None,
                decision_id=None,
                export_id=None,
                source_aggregate_seq=source.aggregate_seq,
                source_updated_at=at,
                created_at=at,
                updated_at=at,
                completed_at=None,
            ),
            occurred_at=at,
            outbox_id=source.outbox_id,
            seq=source.aggregate_seq,
            note_code=note,
            guard_by_seq=not by_waitlist_event,
        )

    async def _title(self, event_id: UUID) -> str | None:
        """The title when the payload has none (R3, R4); the events epic binds the real reader,
        until then the interim adapter raises and the label falls back."""
        try:
            event = await self._events.get_event(event_id)
        except NotImplementedError:  # INTERIM (epic 3): EventReader is not built yet
            return None
        return None if event is None else event.title
