import logging
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any
from uuid import UUID

from app.common.contracts.accounts import AccountReader
from app.modules.requests.application.dto import SourceEventDto
from app.modules.requests.application.operations.apply_source_event_operation import (
    add_note,
    apply_source_event,
    move_existing,
)
from app.modules.requests.domain.entities import Request
from app.modules.requests.domain.enums import (
    ReplyOutcome,
    RequestStatus,
    RequestType,
    StatusDetail,
    SubjectKind,
)
from app.modules.requests.domain.interfaces.repositories import RequestProjectionRepository
from app.modules.requests.domain.rules.case_mapping import (
    IGNORED_KINDS,
    PROJECTED_KINDS,
    case_detail,
)

logger = logging.getLogger(__name__)

TITLE_LIMIT = 80
DECISION_SUBJECTS = frozenset({"moderation_decision", "automated_decision"})


@dataclass(frozen=True, slots=True)
class CaseFacts:
    """The fields of `reports.case.created` and `case.status_changed` this projection uses."""

    case_id: UUID
    case_number: str
    kind: str
    reporter_user_id: UUID | None
    status: str
    occurred_at: datetime
    target_type: str | None = None
    target_id: UUID | None = None
    target_title: str | None = None
    category: str | None = None
    due_at: datetime | None = None
    appeal_subject_type: str | None = None
    appeal_subject_id: UUID | None = None
    outcome: str | None = None
    appeal_outcome: str | None = None
    appeal_until: datetime | None = None


class ProjectCaseUseCase:
    """Report and appeal rows from the reports case events (BRQ-11 S2.1-S2.3, S4.2, A8, A10,
    AC11-AC13; BRQ-02 S8.5, A16; requests-design.md §Case projection).

    Only the reporter's own reports and appeals become rows (R2); an unknown kind or status is
    logged and ignored (R7). `case.created` inserts report `received` or appeal `under_review`;
    an appeal on a moderation decision also moves the decision row to `appealed` (the original
    report of a `case_reply` appeal moves through its own `status_changed`). `status_changed`
    moves the row with the R6 mapping and stores `reply_outcome` (reports only) and
    `appeal_until`; an upheld appeal moves the decision row to `upheld`. Events of an erased
    reporter are dropped first (AD-4)."""

    def __init__(self, projection: RequestProjectionRepository, accounts: AccountReader) -> None:
        self._projection = projection
        self._accounts = accounts

    async def case_created(self, source: SourceEventDto, case: CaseFacts) -> None:
        request_type = await self._request_type(case, "reports.case.created")
        if request_type is None or case.reporter_user_id is None:
            return
        detail = case_detail(request_type, case.status, case.appeal_outcome)
        if detail is None:
            logger.warning(
                "requests_case_status_ignored event=reports.case.created status=%s", case.status
            )
            return
        decision_id = (
            case.appeal_subject_id
            if request_type is RequestType.APPEAL and case.appeal_subject_type in DECISION_SUBJECTS
            else None
        )
        subject = await self._subject(case, decision_id)
        await apply_source_event(
            self._projection,
            template=self._template(
                source, case.reporter_user_id, case, request_type, detail, subject, decision_id
            ),
            occurred_at=case.occurred_at,
            outbox_id=source.outbox_id,
            seq=source.aggregate_seq,
        )
        if decision_id is not None and case.appeal_subject_type == "moderation_decision":
            await move_existing(
                self._projection,
                decision_id,
                detail=StatusDetail.APPEALED,
                occurred_at=case.occurred_at,
                outbox_id=source.outbox_id,
            )

    async def case_status_changed(self, source: SourceEventDto, case: CaseFacts) -> None:
        request_type = await self._request_type(case, "reports.case.status_changed")
        if request_type is None or case.reporter_user_id is None:
            return
        detail = case_detail(request_type, case.status, case.appeal_outcome)
        if detail is None:
            logger.warning(
                "requests_case_status_ignored event=reports.case.status_changed status=%s "
                "appeal_outcome=%s",
                case.status,
                case.appeal_outcome,
            )
            return
        reply_outcome = self._reply_outcome(request_type, case.outcome)
        fields: dict[str, Any] = {"appeal_until": case.appeal_until}
        if reply_outcome is not None:
            fields["reply_outcome"] = reply_outcome.value
        template = self._template(
            source,
            case.reporter_user_id,
            case,
            request_type,
            detail,
            _Subject(SubjectKind.CASE, None, None),
            None,
        )
        await apply_source_event(
            self._projection,
            template=replace(template, reply_outcome=reply_outcome, appeal_until=case.appeal_until),
            occurred_at=case.occurred_at,
            outbox_id=source.outbox_id,
            seq=source.aggregate_seq,
            update_fields=fields,
        )
        if request_type is RequestType.APPEAL and detail is StatusDetail.UPHELD:
            appeal = await self._projection.get_for_update(case.case_id)
            if appeal is not None and appeal.decision_id is not None:
                await move_existing(
                    self._projection,
                    appeal.decision_id,
                    detail=StatusDetail.UPHELD,
                    occurred_at=case.occurred_at,
                    outbox_id=source.outbox_id,
                )

    async def automated_decision_lifted(
        self,
        source: SourceEventDto,
        *,
        automated_decision_id: UUID,
        user_id: UUID,
        lift_reason: str,
        lifted_at: datetime,
    ) -> None:
        """A note on the appeal against the decision; the status is moved by the case events."""
        if await self._accounts.filter_erased([user_id]):
            return
        appeal = await self._projection.find_appeal_by_decision(automated_decision_id)
        if appeal is None or appeal.user_id != user_id:
            return
        await add_note(
            self._projection,
            appeal,
            note_code=lift_reason,
            occurred_at=lifted_at,
            outbox_id=source.outbox_id,
        )

    async def _request_type(self, case: CaseFacts, event_name: str) -> RequestType | None:
        if case.kind in IGNORED_KINDS:
            return None
        request_type = PROJECTED_KINDS.get(case.kind)
        if request_type is None:
            logger.warning("requests_case_kind_ignored event=%s kind=%s", event_name, case.kind)
            return None
        if case.reporter_user_id is None:
            return None
        if await self._accounts.filter_erased([case.reporter_user_id]):
            return None
        return request_type

    async def _subject(self, case: CaseFacts, decision_id: UUID | None) -> _Subject:
        """A case subject is labelled by its case number; an appeal on a moderation decision
        about an event takes the event of that decision (requests-design.md §Row model)."""
        if decision_id is not None:
            decision = await self._projection.get_for_update(decision_id)
            if decision is not None and decision.subject_kind is SubjectKind.EVENT:
                return _Subject(
                    SubjectKind.EVENT, decision.subject_event_id, decision.subject_event_title
                )
        if case.target_type == "event" and case.target_title:
            return _Subject(SubjectKind.CASE, case.target_id, case.target_title[:TITLE_LIMIT])
        return _Subject(SubjectKind.CASE, None, None)

    @staticmethod
    def _reply_outcome(request_type: RequestType, outcome: str | None) -> ReplyOutcome | None:
        """Only the two values of the reporter's own report (A8); never another user's sanction
        beyond them."""
        if request_type is not RequestType.REPORT or outcome is None:
            return None
        try:
            return ReplyOutcome(outcome)
        except ValueError:
            logger.warning("requests_reply_outcome_ignored outcome=%s", outcome)
            return None

    @staticmethod
    def _template(
        source: SourceEventDto,
        owner: UUID,
        case: CaseFacts,
        request_type: RequestType,
        detail: StatusDetail,
        subject: _Subject,
        decision_id: UUID | None,
    ) -> Request:
        at = case.occurred_at
        return Request(
            id=case.case_id,
            user_id=owner,
            type=request_type,
            status=RequestStatus.UNDER_REVIEW,
            status_detail=detail,
            subject_kind=subject.kind,
            subject_event_id=subject.event_id,
            subject_event_title=subject.title,
            case_number=case.case_number,
            report_target_type=case.target_type if request_type is RequestType.REPORT else None,
            report_category=case.category if request_type is RequestType.REPORT else None,
            deadline_at=case.due_at,
            reason_code=None,
            reply_outcome=None,
            appeal_until=None,
            link_expires_at=None,
            join_request_id=None,
            case_id=case.case_id,
            decision_id=decision_id,
            export_id=None,
            source_aggregate_seq=source.aggregate_seq,
            source_updated_at=at,
            created_at=at,
            updated_at=at,
            completed_at=None,
        )


@dataclass(frozen=True, slots=True)
class _Subject:
    kind: SubjectKind
    event_id: UUID | None
    title: str | None
