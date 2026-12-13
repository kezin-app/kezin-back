from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.automated_decisions import AutomatedDecisionNotActive
from app.common.contracts.media import MediaAttachmentService, MediaReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.dto import AdminCaseDetailDto, DecideAppealCommand
from app.modules.reports.application.operations.build_admin_case_detail_operation import (
    build_admin_case_detail,
)
from app.modules.reports.application.operations.close_case_operation import close_case
from app.modules.reports.application.operations.create_moderation_action_operation import (
    CreateActionCommand,
    create_moderation_action,
)
from app.modules.reports.application.operations.lift_automated_decision_operation import (
    lift_automated_decision,
)
from app.modules.reports.domain.entities import AdminActionRecord, AdminCaseState
from app.modules.reports.domain.enums import (
    ActionType,
    ActorKind,
    AppealOutcome,
    AppealSubjectType,
    AutomatedDecisionType,
    CaseKind,
    CaseStatus,
    CloseReason,
    LiftReason,
    ReplyTemplatePurpose,
    TargetType,
)
from app.modules.reports.domain.exceptions import (
    AdminReportCaseClosedError,
    AdminReportNotAnAppealError,
    ReportCaseNotFoundError,
    ReportDecisionNotFoundError,
)
from app.modules.reports.domain.interfaces.repositories import (
    AdminActionRepository,
    AdminCaseRepository,
    AutomatedDecisionRepository,
    CaseClosingRepository,
    ModerationActionRepository,
    ReplyTemplateRepository,
    UnitOfWork,
)
from app.modules.reports.domain.rules.case_reply import (
    check_appeal_pause,
    check_template,
    fill_case_number,
)
from app.modules.reports.domain.rules.moderation_actions import NOT_REVERTIBLE


class DecideAdminAppealUseCase:
    """`admin_reports_decide_appeal` (reports.admin.yaml; BRQ-13 A4, A10, R1, 4.6; BRQ-11 S4,
    A10; BRQ-02 R5).

    Roles: super_admin, admin, moderator. Order: lock the appeal (REPORT_CASE_NOT_FOUND,
    ADMIN_REPORT_NOT_AN_APPEAL, ADMIN_REPORT_CASE_CLOSED), check the `appeal_decision` template
    for the outcome (ADMIN_REPORT_TEMPLATE_NOT_FOUND), refuse the reviewer's own S1 decision for
    24 hours after the appeal was filed (ADMIN_REPORT_APPEAL_PAUSE_ACTIVE with `retry_at`).
    `upheld` reverts the subject in this transaction: a `restore` of the appealed moderation
    action, or the lift of the automated decision with its `lift_automated_decision` action
    row (both on the appeal case, rule and reason from the request); a subject already
    reverted or lifted is left as it is. `rejected` keeps it. The reply is stored, the appeal
    closes `replied_final` through `close_case` (N10), and an appealed case reply closes
    `appeal_finished`. Audit last, commit. One clock reading.
    """

    def __init__(
        self,
        cases: AdminCaseRepository,
        admin_actions: AdminActionRepository,
        actions: ModerationActionRepository,
        decisions: AutomatedDecisionRepository,
        closing: CaseClosingRepository,
        templates: ReplyTemplateRepository,
        people: PersonReader,
        accounts: AccountReader,
        media: MediaReader,
        attachments: MediaAttachmentService,
        outbox: EventOutbox,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._cases = cases
        self._admin_actions = admin_actions
        self._actions = actions
        self._decisions = decisions
        self._closing = closing
        self._templates = templates
        self._people = people
        self._accounts = accounts
        self._media = media
        self._attachments = attachments
        self._outbox = outbox
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, case_id: UUID, command: DecideAppealCommand
    ) -> AdminCaseDetailDto:
        now = self._clock()
        try:
            appeal = await self._lock_open_appeal(case_id)
            template = await self._templates.get_active(command.template_id)
            check_template(
                template, ReplyTemplatePurpose.APPEAL_DECISION, command.appeal_outcome.value
            )
            action, original = await self._subject(appeal, principal.user_id, now)
            remedy_action_id = None
            if command.appeal_outcome is AppealOutcome.UPHELD:
                remedy_action_id = await self._revert(appeal, action, command, principal, now)
            await self._cases.apply_appeal_decision(
                appeal.id,
                appeal_outcome=command.appeal_outcome,
                reply_text=fill_case_number(command.reply_text, appeal.case_number),
                template_id=command.template_id,
                moves_to_decided=appeal.status is not CaseStatus.DECIDED,
                staff_id=principal.user_id,
                now=now,
            )
            await self._close(appeal.id, CloseReason.REPLIED_FINAL, command.appeal_outcome, now)
            if original is not None and original.status is CaseStatus.APPEALED:
                await self._close(original.id, CloseReason.APPEAL_FINISHED, None, now)
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="reports.case.appeal_decision",
                module="reports",
                object_type="report_case",
                object_id=appeal.id,
                case_id=appeal.id,
                rule_code=command.rule_code,
                reason=command.reason,
                details={
                    "appeal_outcome": command.appeal_outcome.value,
                    "appeal_subject_type": _value(appeal.appeal_subject_type),
                    "template_id": str(command.template_id),
                    "remedy_action_id": None if remedy_action_id is None else str(remedy_action_id),
                },
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return await build_admin_case_detail(
            case_id,
            cases=self._cases,
            actions=self._admin_actions,
            people=self._people,
            accounts=self._accounts,
            media=self._media,
            now=now,
        )

    async def _lock_open_appeal(self, case_id: UUID) -> AdminCaseState:
        appeal = await self._cases.lock_case(case_id)
        if appeal is None:
            raise ReportCaseNotFoundError
        if appeal.kind is not CaseKind.APPEAL:
            raise AdminReportNotAnAppealError
        if appeal.status is CaseStatus.CLOSED:
            raise AdminReportCaseClosedError
        return appeal

    async def _subject(
        self, appeal: AdminCaseState, staff_id: UUID, now: datetime
    ) -> tuple[AdminActionRecord | None, AdminCaseState | None]:
        """The appealed moderation action or case reply, after the A4 pause check. An automated
        decision has no staff author, so it never pauses."""
        if appeal.appeal_subject_type is AppealSubjectType.MODERATION_DECISION:
            action = (
                None
                if appeal.appeal_of_action_id is None
                else await self._admin_actions.get(appeal.appeal_of_action_id)
            )
            if action is None:
                raise ReportDecisionNotFoundError
            check_appeal_pause(
                decided_by_staff_id=action.actor_staff_id,
                decision_severity=action.severity,
                reviewer_staff_id=staff_id,
                appeal_created_at=appeal.created_at,
                now=now,
            )
            return action, None
        if appeal.appeal_subject_type is AppealSubjectType.CASE_REPLY:
            original = (
                None
                if appeal.appeal_of_case_id is None
                else await self._cases.lock_case(appeal.appeal_of_case_id)
            )
            if original is None:
                raise ReportCaseNotFoundError
            check_appeal_pause(
                decided_by_staff_id=original.replied_by_staff_id,
                decision_severity=original.severity,
                reviewer_staff_id=staff_id,
                appeal_created_at=appeal.created_at,
                now=now,
            )
            return None, original
        return None, None

    async def _revert(
        self,
        appeal: AdminCaseState,
        action: AdminActionRecord | None,
        command: DecideAppealCommand,
        principal: StaffPrincipal,
        now: datetime,
    ) -> UUID | None:
        """The remedy of an upheld appeal; None when there is nothing left to revert. A case
        reply is corrected by actions on the original case, taken before the decision while
        that case is still `appealed`."""
        if action is not None:
            # A warning has no effect to revert; the upheld outcome is the remedy.
            if action.reverted_by_action_id is not None or action.action_type in NOT_REVERTIBLE:
                return None
            return await self._add_action(
                CreateActionCommand(
                    action_type=ActionType.RESTORE,
                    actor_kind=ActorKind.STAFF,
                    case_id=appeal.id,
                    actor_staff_id=principal.user_id,
                    rule_code=command.rule_code,
                    reason=command.reason,
                    severity=action.severity,
                    restore_reason=LiftReason.APPEAL_UPHELD,
                    reverts_action_id=action.id,
                ),
                now,
            )
        decision_id = appeal.appeal_of_automated_decision_id
        if (
            appeal.appeal_subject_type is not AppealSubjectType.AUTOMATED_DECISION
            or not decision_id
        ):
            return None
        try:
            decision = await lift_automated_decision(
                decision_id,
                LiftReason.APPEAL_UPHELD,
                decisions=self._decisions,
                outbox=self._outbox,
                now=now,
            )
        except AutomatedDecisionNotActive:
            return None
        is_event = decision.decision_type is AutomatedDecisionType.EVENT_AUTO_HIDE
        return await self._add_action(
            CreateActionCommand(
                action_type=ActionType.LIFT_AUTOMATED_DECISION,
                actor_kind=ActorKind.STAFF,
                target_type=TargetType.EVENT if is_event else TargetType.USER,
                target_id=decision.subject_id if is_event else decision.user_id,
                subject_user_id=decision.user_id,
                case_id=appeal.id,
                actor_staff_id=principal.user_id,
                rule_code=command.rule_code,
                reason=command.reason,
                restore_reason=LiftReason.APPEAL_UPHELD,
                automated_decision_id=decision_id,
            ),
            now,
        )

    async def _add_action(self, command: CreateActionCommand, now: datetime) -> UUID:
        created = await create_moderation_action(
            command, actions=self._actions, outbox=self._outbox, now=now
        )
        return created.action.id

    async def _close(
        self,
        case_id: UUID,
        reason: CloseReason,
        appeal_outcome: AppealOutcome | None,
        now: datetime,
    ) -> None:
        case = await self._closing.lock_case(case_id)
        if case is None:
            raise ReportCaseNotFoundError
        await close_case(
            case,
            reason,
            appeal_outcome=appeal_outcome,
            cases=self._closing,
            media=self._attachments,
            outbox=self._outbox,
            session=self._session,
            now=now,
        )


def _value(subject_type: AppealSubjectType | None) -> str | None:
    return None if subject_type is None else subject_type.value
