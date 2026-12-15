from datetime import datetime
from uuid import UUID

from app.common.contracts.accounts import AccountReader
from app.common.contracts.event_facts import EventReader
from app.modules.requests.application.dto import SourceEventDto
from app.modules.requests.application.operations.apply_source_event_operation import (
    apply_source_event,
    move_existing,
)
from app.modules.requests.domain.entities import Request
from app.modules.requests.domain.enums import RequestStatus, RequestType, StatusDetail, SubjectKind
from app.modules.requests.domain.interfaces.repositories import RequestProjectionRepository


class ProjectModerationDecisionUseCase:
    """Moderation decision rows of the sanctioned user (BRQ-11 AC11, S4.2; BRQ-02 A16;
    requests-design.md §Case projection). `moderation_action.applied` with an appeal window and a
    subject user inserts `applied` with the rule code as reason and `appeal_until`; the subject is
    the event when the target is an event, else the account. `reverted` lifts the decision it
    reverses (the restore action is another aggregate, so the state machine is the guard).
    Events of an erased user are dropped first (AD-4)."""

    def __init__(
        self,
        projection: RequestProjectionRepository,
        accounts: AccountReader,
        events: EventReader,
    ) -> None:
        self._projection = projection
        self._accounts = accounts
        self._events = events

    async def applied(
        self,
        source: SourceEventDto,
        *,
        action_id: UUID,
        case_id: UUID | None,
        subject_user_id: UUID | None,
        target_type: str,
        target_id: UUID,
        rule_code: str | None,
        appeal_until: datetime | None,
        occurred_at: datetime,
    ) -> None:
        if appeal_until is None or subject_user_id is None:
            return
        if await self._accounts.filter_erased([subject_user_id]):
            return
        is_event = target_type == "event"
        await apply_source_event(
            self._projection,
            template=Request(
                id=action_id,
                user_id=subject_user_id,
                type=RequestType.MODERATION_DECISION,
                status=RequestStatus.DONE,
                status_detail=StatusDetail.APPLIED,
                subject_kind=SubjectKind.EVENT if is_event else SubjectKind.ACCOUNT,
                subject_event_id=target_id if is_event else None,
                subject_event_title=await self._title(target_id) if is_event else None,
                case_number=None,
                report_target_type=None,
                report_category=None,
                deadline_at=None,
                reason_code=rule_code,
                reply_outcome=None,
                appeal_until=appeal_until,
                link_expires_at=None,
                join_request_id=None,
                case_id=case_id,
                decision_id=action_id,
                export_id=None,
                source_aggregate_seq=source.aggregate_seq,
                source_updated_at=occurred_at,
                created_at=occurred_at,
                updated_at=occurred_at,
                completed_at=None,
            ),
            occurred_at=occurred_at,
            outbox_id=source.outbox_id,
            seq=source.aggregate_seq,
        )

    async def reverted(
        self,
        source: SourceEventDto,
        *,
        reverted_action_id: UUID,
        subject_user_id: UUID | None,
        lift_reason: str,
        occurred_at: datetime,
    ) -> None:
        if subject_user_id is None or await self._accounts.filter_erased([subject_user_id]):
            return
        await move_existing(
            self._projection,
            reverted_action_id,
            detail=StatusDetail.LIFTED,
            occurred_at=occurred_at,
            outbox_id=source.outbox_id,
            note_code=lift_reason,
        )

    async def _title(self, event_id: UUID) -> str | None:
        """The event title for the label (R3); the events epic binds the real reader, until then
        the interim adapter raises and the label falls back."""
        try:
            event = await self._events.get_event(event_id)
        except NotImplementedError:  # INTERIM (epic 3): EventReader is not built yet
            return None
        return None if event is None else event.title
