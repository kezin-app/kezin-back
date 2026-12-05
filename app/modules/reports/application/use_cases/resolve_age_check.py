from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.dto import AdminActionDto, ResolveAgeCheckCommand
from app.modules.reports.application.operations.create_moderation_action_operation import (
    CreateActionCommand,
    create_moderation_action,
)
from app.modules.reports.application.operations.load_admin_action_dtos_operation import (
    load_admin_action_dtos,
)
from app.modules.reports.domain.entities import AdminActionRecord, ModerationActionRecord
from app.modules.reports.domain.enums import ActionType, ActorKind, AgeCheckOutcome, LiftReason
from app.modules.reports.domain.events import age_check_confirmed_event
from app.modules.reports.domain.exceptions import ReportDecisionNotFoundError
from app.modules.reports.domain.interfaces.repositories import (
    AdminActionRepository,
    AgeCheckRepository,
    ModerationActionRepository,
    UnitOfWork,
)
from app.modules.reports.domain.rules.age_checks import check_age_check_reason, pending_age_check


class ResolveAgeCheckUseCase:
    """`admin_reports_resolve_age_check` (reports.admin.yaml; BRQ-13 A7; BRQ-01 A15; Decision
    Q-REPORTS-7).

    Roles: super_admin, admin, moderator. Order: rule and reason (ADMIN_REPORT_RULE_REQUIRED),
    find the action (REPORT_DECISION_NOT_FOUND), lock its case then the action, as a staff
    action does, and check the age check still runs (ADMIN_REPORT_AGE_CHECK_NOT_PENDING).
    `refuted`: the person proved 18+, a `restore` reverts the suspension through
    `create_moderation_action` (`reports.moderation_action.reverted`). `confirmed_minor`: the
    suspension stays and `reports.age_check.confirmed` lets users delete the account
    (`under_age`). The outcome is stored on the suspension, the audit entry is written last,
    commit. Returns the suspension. One clock reading.
    """

    def __init__(
        self,
        actions: ModerationActionRepository,
        age_checks: AgeCheckRepository,
        admin_actions: AdminActionRepository,
        people: PersonReader,
        accounts: AccountReader,
        outbox: EventOutbox,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._actions = actions
        self._age_checks = age_checks
        self._admin_actions = admin_actions
        self._people = people
        self._accounts = accounts
        self._outbox = outbox
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, action_id: UUID, command: ResolveAgeCheckCommand
    ) -> AdminActionDto:
        now = self._clock()
        check_age_check_reason(command.rule_code, command.reason)
        try:
            stored = await self._admin_actions.get(action_id)
            if stored is None:
                raise ReportDecisionNotFoundError
            if stored.case_id is not None:
                await self._actions.case_exists(stored.case_id)
            action = pending_age_check(await self._actions.lock_action(action_id))
            restore_id = None
            if command.outcome is AgeCheckOutcome.REFUTED:
                restore_id = await self._restore(principal, action, stored, command, now)
            await self._age_checks.decide_age_check(
                action.id, command.outcome, principal.user_id, now
            )
            if command.outcome is AgeCheckOutcome.CONFIRMED_MINOR:
                await self._outbox.emit(age_check_confirmed_event(action, confirmed_at=now))
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="reports.age_check.resolve",
                module="reports",
                object_type="moderation_action",
                object_id=action.id,
                case_id=action.case_id,
                rule_code=command.rule_code,
                reason=command.reason,
                evidence_ref=command.evidence_ref,
                details={
                    "outcome": command.outcome.value,
                    "subject_user_id": _text(action.subject_user_id),
                    "restore_action_id": _text(restore_id),
                },
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        record = await self._admin_actions.get(action_id)
        if record is None:
            raise ReportDecisionNotFoundError
        (dto,) = await load_admin_action_dtos(
            [record], people=self._people, accounts=self._accounts, now=now
        )
        return dto

    async def _restore(
        self,
        principal: StaffPrincipal,
        action: ModerationActionRecord,
        stored: AdminActionRecord,
        command: ResolveAgeCheckCommand,
        now: datetime,
    ) -> UUID:
        created = await create_moderation_action(
            CreateActionCommand(
                action_type=ActionType.RESTORE,
                actor_kind=ActorKind.STAFF,
                case_id=action.case_id,
                group_id=action.group_id,
                actor_staff_id=principal.user_id,
                rule_code=command.rule_code,
                reason=command.reason,
                restore_reason=LiftReason.MODERATOR_LIFTED,
                reverts_action_id=action.id,
                evidence_ref=command.evidence_ref,
                authority_order_ref=stored.authority_order_ref,
            ),
            actions=self._actions,
            outbox=self._outbox,
            now=now,
        )
        return created.action.id


def _text(value: UUID | None) -> str | None:
    return None if value is None else str(value)
