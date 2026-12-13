from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.automated_decisions import AutomatedDecisionNotActive
from app.common.contracts.moderation_targets import ModerationTargetReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.dto import AdminActionDto, CreateAdminActionCommand
from app.modules.reports.application.operations.create_moderation_action_operation import (
    CreateActionCommand,
    create_moderation_action,
)
from app.modules.reports.application.operations.lift_automated_decision_operation import (
    lift_automated_decision,
)
from app.modules.reports.application.operations.load_admin_action_dtos_operation import (
    load_admin_action_dtos,
)
from app.modules.reports.domain.entities import AdminCaseState
from app.modules.reports.domain.enums import (
    ActionType,
    ActorKind,
    CaseStatus,
    LiftReason,
    Severity,
    TargetType,
)
from app.modules.reports.domain.exceptions import (
    AdminReportCaseClosedError,
    AdminReportFieldInvalidError,
    AdminReportTargetNotFoundError,
    AdminReportTriageRequiredError,
    ReportAutomatedDecisionNotFoundError,
    ReportCaseNotFoundError,
    ReportDecisionNotFoundError,
)
from app.modules.reports.domain.interfaces.repositories import (
    AdminActionRepository,
    AdminCaseRepository,
    AutomatedDecisionRepository,
    ModerationActionRepository,
    UnitOfWork,
)
from app.modules.reports.domain.rules.admin_action_request import (
    check_review_round,
    validate_admin_action_fields,
)
from app.modules.reports.domain.rules.case_reply import decides_case
from app.modules.reports.domain.rules.moderation_actions import validate_action


class CreateAdminActionUseCase:
    """`admin_reports_create_action` (reports.admin.yaml; BRQ-13 S2 steps 1-4, S1 step 4, R5, R6,
    A5-A8, A10, A18, AC5-AC7, AC14; BRQ-04 S4, A11; BRQ-11 A12, R4, R10; BRQ-01 A15).

    Roles: super_admin, admin, moderator. Order: request rules (VALIDATION_FAILED and the type,
    rule and duration rules of D-34), lock the case (REPORT_CASE_NOT_FOUND,
    ADMIN_REPORT_CASE_CLOSED; ADMIN_REPORT_TRIAGE_REQUIRED for a ban on a case staff have not
    triaged) and check the review round of approve / decline, find the subject
    (the case target, the decision of a lift, or the target reader with the staff member as
    viewer; ADMIN_REPORT_TARGET_NOT_FOUND), lift the automated decision for
    `lift_automated_decision`, insert the action through `create_moderation_action` (the only
    insert; it emits `applied` or `reverted` in this transaction), audit last, commit. A group
    case gives the action its group. A missing severity takes the case's; a ban on a case always
    takes the severity staff set at triage, which sets the cooling period (A5, D-39). A ban
    without a case (authority order) takes the request's. A non-interim action
    on an `event_review` or `staff_report` case is its decision: the case moves to `decided`,
    leaves the queue and closes 14 days later (BRQ-13 S1 steps 5-6, 4.6). One clock reading.
    """

    def __init__(
        self,
        cases: AdminCaseRepository,
        actions: ModerationActionRepository,
        admin_actions: AdminActionRepository,
        decisions: AutomatedDecisionRepository,
        target_readers: Mapping[str, ModerationTargetReader],
        people: PersonReader,
        accounts: AccountReader,
        outbox: EventOutbox,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._cases = cases
        self._actions = actions
        self._admin_actions = admin_actions
        self._decisions = decisions
        self._target_readers = target_readers
        self._people = people
        self._accounts = accounts
        self._outbox = outbox
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, command: CreateAdminActionCommand
    ) -> AdminActionDto:
        now = self._clock()
        _validate_request(command)
        try:
            case = await self._lock_open_case(command.case_id)
            severity = _action_severity(command, case)
            check_review_round(
                action_type=command.action_type,
                case_kind=None if case is None else case.kind,
                case_review_round=None if case is None else case.review_round,
                review_round=command.review_round,
            )
            if command.action_type is ActionType.LIFT_AUTOMATED_DECISION:
                subject_user_id: UUID | None = await self._lift(command, now)
            else:
                subject_user_id = await self._subject(command, case, principal.user_id)
            created = await create_moderation_action(
                CreateActionCommand(
                    action_type=command.action_type,
                    actor_kind=ActorKind.STAFF,
                    target_type=command.target_type,
                    target_id=command.target_id,
                    subject_user_id=subject_user_id,
                    case_id=command.case_id,
                    group_id=None if case is None else case.group_id,
                    actor_staff_id=principal.user_id,
                    restriction_kind=command.restriction_kind,
                    duration_days=command.duration_days,
                    rule_code=command.rule_code,
                    reason=command.reason,
                    severity=severity,
                    is_interim=command.is_interim,
                    is_suspected_minor=command.is_suspected_minor,
                    expected_target_state=command.expected_target_state,
                    review_round=command.review_round,
                    restore_reason=command.restore_reason,
                    reverts_action_id=command.reverts_action_id,
                    automated_decision_id=command.automated_decision_id,
                    evidence_ref=command.evidence_ref,
                    authority_order_ref=command.authority_order_ref,
                ),
                actions=self._actions,
                outbox=self._outbox,
                now=now,
            )
            action = created.action
            if case is not None and decides_case(
                case.kind, case.status, is_interim=command.is_interim
            ):
                await self._cases.mark_decided(case.id, principal.user_id, now)
            await audit_write(
                self._audit,
                self._session,
                principal,
                action=f"reports.action.{action.action_type.value}",
                module="reports",
                object_type="moderation_action",
                object_id=action.id,
                case_id=action.case_id,
                rule_code=action.rule_code,
                reason=action.reason,
                evidence_ref=action.evidence_ref,
                authority_order_ref=action.authority_order_ref,
                details={
                    "target_type": action.target_type.value,
                    "target_id": str(action.target_id),
                    "duration_days": command.duration_days,
                    "is_interim": action.is_interim,
                    "reverts_action_id": _text(action.reverts_action_id),
                    "automated_decision_id": _text(action.automated_decision_id),
                },
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        record = await self._admin_actions.get(action.id)
        if record is None:
            raise ReportDecisionNotFoundError
        (dto,) = await load_admin_action_dtos(
            [record], people=self._people, accounts=self._accounts, now=now
        )
        return dto

    async def _lock_open_case(self, case_id: UUID | None) -> AdminCaseState | None:
        if case_id is None:
            return None
        case = await self._cases.lock_case(case_id)
        if case is None:
            raise ReportCaseNotFoundError
        if case.status is CaseStatus.CLOSED:
            raise AdminReportCaseClosedError
        return case

    async def _subject(
        self, command: CreateAdminActionCommand, case: AdminCaseState | None, staff_id: UUID
    ) -> UUID | None:
        """The user the action is about: none yet for a restore (the operation takes it from the
        reverted action), the case target's owner, else the target as staff see it."""
        if command.action_type is ActionType.RESTORE:
            return None
        is_user = command.target_type is TargetType.USER
        if case is not None and _is_case_target(command, case):
            return command.target_id if is_user else case.target_owner_user_id
        reader = self._target_readers.get(command.target_type.value)
        snapshot = (
            None
            if reader is None
            else await reader.snapshot(command.target_type.value, command.target_id, staff_id)
        )
        if snapshot is None:
            raise AdminReportTargetNotFoundError
        return command.target_id if is_user else snapshot.owner_user_id

    async def _lift(self, command: CreateAdminActionCommand, now: datetime) -> UUID:
        """Lift the decision (`reports.automated_decision.lifted`) and return its user. The target
        is the decision's user, or its event for an event auto-hide."""
        decision_id = command.automated_decision_id
        if decision_id is None:
            raise AdminReportFieldInvalidError("automated_decision_id")
        decision = await self._decisions.lock(decision_id)
        if decision is None:
            raise ReportAutomatedDecisionNotFoundError
        expected_target = (
            decision.user_id if command.target_type is TargetType.USER else decision.subject_id
        )
        if command.target_id != expected_target:
            raise AdminReportTargetNotFoundError
        try:
            await lift_automated_decision(
                decision_id,
                command.restore_reason or LiftReason.MODERATOR_LIFTED,
                decisions=self._decisions,
                outbox=self._outbox,
                now=now,
            )
        except AutomatedDecisionNotActive as error:
            raise ReportAutomatedDecisionNotFoundError from error
        return decision.user_id


def _validate_request(command: CreateAdminActionCommand) -> None:
    validate_admin_action_fields(
        action_type=command.action_type,
        target_type=command.target_type,
        restore_reason=command.restore_reason,
        reverts_action_id=command.reverts_action_id,
        automated_decision_id=command.automated_decision_id,
        expected_target_state=command.expected_target_state,
        review_round=command.review_round,
    )
    if command.action_type is not ActionType.RESTORE:
        validate_action(
            action_type=command.action_type,
            target_type=command.target_type,
            restriction_kind=command.restriction_kind,
            duration_days=command.duration_days,
            rule_code=command.rule_code,
            reason=command.reason,
            is_suspected_minor=command.is_suspected_minor,
        )


def _action_severity(
    command: CreateAdminActionCommand, case: AdminCaseState | None
) -> Severity | None:
    if case is None:
        return command.severity
    if command.action_type is not ActionType.BAN:
        return command.severity or case.severity
    if case.triaged_at is None:
        raise AdminReportTriageRequiredError
    return case.severity


def _is_case_target(command: CreateAdminActionCommand, case: AdminCaseState) -> bool:
    return case.target_type is command.target_type and case.target_id == command.target_id


def _text(value: UUID | None) -> str | None:
    return None if value is None else str(value)
