from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.media import MediaReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.dto import AdminCaseDetailDto, ReplyToCaseCommand
from app.modules.reports.application.operations.build_admin_case_detail_operation import (
    build_admin_case_detail,
)
from app.modules.reports.domain.entities import AdminCaseState, CaseStatusChange
from app.modules.reports.domain.enums import CaseOutcome, CaseStatus
from app.modules.reports.domain.events import case_status_changed_event
from app.modules.reports.domain.exceptions import (
    AdminReportActionRequiredError,
    ReportCaseNotFoundError,
)
from app.modules.reports.domain.interfaces.repositories import (
    AdminActionRepository,
    AdminCaseRepository,
    ReplyTemplateRepository,
    UnitOfWork,
)
from app.modules.reports.domain.rules.case_reply import (
    appeal_until,
    check_bad_faith,
    check_reply_allowed,
    check_template,
    fill_case_number,
    is_replyable,
    reply_purpose,
)


class ReplyToAdminCaseUseCase:
    """`admin_reports_reply_to_case` (reports.admin.yaml; BRQ-13 S1 steps 5-6, A3, R1, 4.6;
    BRQ-11 S2 step 3, R3, R4, A8).

    Roles: super_admin, admin, moderator. Order: bad faith only with `no_violation_found`
    (VALIDATION_FAILED), lock the case (REPORT_CASE_NOT_FOUND; a case that is not a report or
    guest complaint awaiting its reply is ADMIN_REPORT_REPLY_NOT_ALLOWED), check the template
    (purpose by kind, outcome; ADMIN_REPORT_TEMPLATE_NOT_FOUND), `action_taken` needs an action
    on the case or its group (ADMIN_REPORT_ACTION_REQUIRED). With `apply_to_group` the same
    reply goes to every other member case still awaiting one, each with its own case number in
    place of `{case_number}` (and of the opened case's number). Each case moves through
    `decided` to `answered` with `appeal_until` = now + 14 days and emits
    `reports.case.status_changed` (N10; guest complaints by e-mail). The group's nearest
    deadline is refreshed, one audit entry per case is written last, commit. One clock reading.
    """

    def __init__(
        self,
        cases: AdminCaseRepository,
        actions: AdminActionRepository,
        templates: ReplyTemplateRepository,
        people: PersonReader,
        accounts: AccountReader,
        media: MediaReader,
        outbox: EventOutbox,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._cases = cases
        self._actions = actions
        self._templates = templates
        self._people = people
        self._accounts = accounts
        self._media = media
        self._outbox = outbox
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, case_id: UUID, command: ReplyToCaseCommand
    ) -> AdminCaseDetailDto:
        now = self._clock()
        check_bad_faith(command.outcome, command.is_bad_faith)
        try:
            # Every reply that fans out locks the group's open cases, the requested one included,
            # in id order before anything else, so two replies on members of one group queue up
            # instead of deadlocking (the invitation-file decision takes the file lock first and
            # then the same id order).
            group_id = await self._cases.get_group_id(case_id)
            if command.apply_to_group and group_id is not None:
                await self._cases.open_member_case_ids(group_id)
            case = await self._cases.lock_case(case_id)
            if case is None:
                raise ReportCaseNotFoundError
            check_reply_allowed(case.kind, case.status)
            template = await self._templates.get_active(command.template_id)
            check_template(template, reply_purpose(case.kind), command.outcome.value)
            if (
                command.outcome is CaseOutcome.ACTION_TAKEN
                and not await self._cases.has_decision_action(case.id, case.group_id)
            ):
                raise AdminReportActionRequiredError
            replied = [case]
            if command.apply_to_group and case.group_id is not None:
                replied.extend(await self._group_members(case, case.group_id))
            until = appeal_until(now)
            for member in replied:
                await self._reply(
                    member,
                    command,
                    fill_case_number(
                        command.reply_text,
                        member.case_number,
                        opened_case_number=case.case_number,
                    ),
                    _bad_faith(member, case, command),
                    principal.user_id,
                    until,
                    now,
                )
            if case.group_id is not None:
                await self._cases.refresh_group_due(case.group_id)
            for member in replied:
                await audit_write(
                    self._audit,
                    self._session,
                    principal,
                    action="reports.case.reply",
                    module="reports",
                    object_type="report_case",
                    object_id=member.id,
                    case_id=member.id,
                    details={
                        "outcome": command.outcome.value,
                        "template_id": str(command.template_id),
                        "is_bad_faith": _bad_faith(member, case, command),
                        "group_id": None if member.group_id is None else str(member.group_id),
                        "applied_from_case_id": None if member.id == case.id else str(case.id),
                    },
                )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return await build_admin_case_detail(
            case_id,
            cases=self._cases,
            actions=self._actions,
            people=self._people,
            accounts=self._accounts,
            media=self._media,
            now=now,
        )

    async def _group_members(self, case: AdminCaseState, group_id: UUID) -> list[AdminCaseState]:
        """The other member cases still awaiting a reply, locked in id order."""
        members: list[AdminCaseState] = []
        for member_id in await self._cases.open_member_case_ids(group_id):
            if member_id == case.id:
                continue
            member = await self._cases.lock_case(member_id)
            if member is not None and is_replyable(member.kind, member.status):
                members.append(member)
        return members

    async def _reply(
        self,
        member: AdminCaseState,
        command: ReplyToCaseCommand,
        reply_text: str,
        is_bad_faith: bool,
        staff_id: UUID,
        until: datetime,
        now: datetime,
    ) -> None:
        await self._cases.apply_reply(
            member.id,
            outcome=command.outcome,
            reply_text=reply_text,
            template_id=command.template_id,
            is_bad_faith=is_bad_faith,
            appeal_until=until,
            moves_to_decided=member.status is not CaseStatus.DECIDED,
            staff_id=staff_id,
            now=now,
        )
        await self._outbox.emit(
            case_status_changed_event(
                CaseStatusChange(
                    case_id=member.id,
                    case_number=member.case_number,
                    kind=member.kind,
                    reporter_user_id=member.reporter_user_id,
                    reporter_email=member.reporter_email,
                    previous_status=member.status,
                    status=CaseStatus.ANSWERED,
                    outcome=command.outcome,
                    appeal_outcome=None,
                    appeal_until=until,
                    notify_subject_user_id=member.reporter_user_id,
                    occurred_at=now,
                )
            )
        )


def _bad_faith(member: AdminCaseState, case: AdminCaseState, command: ReplyToCaseCommand) -> bool:
    """Bad faith is a judgement about one reporter: only the case the moderator opened."""
    return command.is_bad_faith and member.id == case.id
