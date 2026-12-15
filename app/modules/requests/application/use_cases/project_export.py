from datetime import date, datetime
from uuid import UUID

from app.common.contracts.accounts import AccountReader
from app.modules.requests.application.dto import SourceEventDto
from app.modules.requests.application.operations.apply_source_event_operation import (
    apply_source_event,
)
from app.modules.requests.domain.entities import Request
from app.modules.requests.domain.enums import RequestStatus, RequestType, StatusDetail, SubjectKind
from app.modules.requests.domain.interfaces.repositories import RequestProjectionRepository
from app.modules.requests.domain.rules.export_deadline import export_deadline


class ProjectExportUseCase:
    """The data export rows from the users events (BRQ-02 S6.2, S6.3, A12, AC14; Q-REQUESTS-2;
    requests-design.md §Export projection). `requested` inserts `preparing` with `deadline_at` from
    `due_on`; `ready` moves to `ready` with `link_expires_at` and completes the row; `expired` ends
    it. The request id is the export id. An event for an export with no row creates it (R4);
    the events of an erased user are dropped first (AD-4)."""

    def __init__(self, projection: RequestProjectionRepository, accounts: AccountReader) -> None:
        self._projection = projection
        self._accounts = accounts

    async def apply(
        self,
        source: SourceEventDto,
        *,
        export_id: UUID,
        user_id: UUID,
        detail: StatusDetail,
        at: datetime,
        due_on: date | None = None,
        link_expires_at: datetime | None = None,
    ) -> None:
        if await self._accounts.filter_erased([user_id]):
            return
        deadline_at = None if due_on is None else export_deadline(due_on)
        await apply_source_event(
            self._projection,
            template=Request(
                id=export_id,
                user_id=user_id,
                type=RequestType.EXPORT,
                status=RequestStatus.UNDER_REVIEW,
                status_detail=detail,
                subject_kind=SubjectKind.ACCOUNT,
                subject_event_id=None,
                subject_event_title=None,
                case_number=None,
                report_target_type=None,
                report_category=None,
                deadline_at=deadline_at,
                reason_code=None,
                reply_outcome=None,
                appeal_until=None,
                link_expires_at=link_expires_at,
                join_request_id=None,
                case_id=None,
                decision_id=None,
                export_id=export_id,
                source_aggregate_seq=source.aggregate_seq,
                source_updated_at=at,
                created_at=at,
                updated_at=at,
                completed_at=None,
            ),
            occurred_at=at,
            outbox_id=source.outbox_id,
            seq=source.aggregate_seq,
            update_fields=None if link_expires_at is None else {"link_expires_at": link_expires_at},
        )
