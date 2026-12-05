from collections.abc import Mapping, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.invitation_files import InvitationAdminReader
from app.common.contracts.people import PersonReader
from app.common.events.outbox import EventOutbox
from app.modules.reports.application.dto import InvitationFileDto, ResolveInvitationFileCommand
from app.modules.reports.application.operations.build_invitation_file_operation import (
    build_invitation_file,
)
from app.modules.reports.application.operations.create_moderation_action_operation import (
    CreateActionCommand,
    create_moderation_action,
)
from app.modules.reports.domain.entities import (
    AdminCaseState,
    CaseStatusChange,
    InvitationFileState,
    ReplyTemplateRecord,
)
from app.modules.reports.domain.enums import (
    ActorKind,
    AutomatedDecisionType,
    CaseOutcome,
    CaseStatus,
    GroupDecision,
    ReplyTemplatePurpose,
    TargetType,
)
from app.modules.reports.domain.events import case_status_changed_event
from app.modules.reports.domain.exceptions import (
    AdminReportFileNotFoundError,
    AdminReportTemplateNotFoundError,
)
from app.modules.reports.domain.interfaces.repositories import (
    AdminCaseRepository,
    AutomatedDecisionRepository,
    InvitationFileRepository,
    ModerationActionRepository,
    ReplyTemplateRepository,
    UnitOfWork,
)
from app.modules.reports.domain.rules.case_reply import appeal_until, check_template, is_replyable
from app.modules.reports.domain.rules.invitation_files import (
    DEFAULT_REPLY_LANGUAGE,
    FileMeasure,
    file_reply_outcome,
    file_reply_text,
    is_cooldown_in_effect,
    open_file,
    plan_file_measure,
)


class ResolveInvitationFileUseCase:
    """`admin_reports_resolve_invitation_file` (reports.admin.yaml; BRQ-13 S9 steps 3-5, R15,
    A24, A25, AC20, AC21, 4.6; BRQ-11 A8, A13; BRQ-07 A6).

    Roles: super_admin, admin, moderator. Order: find the file (ADMIN_REPORT_FILE_NOT_FOUND),
    lock its member cases then the file, as closing a case does, refuse a decided one
    (ADMIN_REPORT_FILE_ALREADY_DECIDED), and read the members again under the file lock so a
    report that joined meanwhile is answered too. Plan the measure (ADMIN_REPORT_RULE_REQUIRED,
    ADMIN_REPORT_DURATION_INVALID): a warning or an invitation cooldown writes one action on the
    sender with the file's `group_id` through `create_moderation_action`, whose `applied` event
    gives the sender N11 without reporters or invitations; an active automatic cooldown is
    confirmed and no second action is written. Check the `invitation_file` template for the
    outcome (ADMIN_REPORT_TEMPLATE_NOT_FOUND). Every member case still awaiting its reply gets
    the template text in the reporter's language and moves through `decided` to `answered`
    with its own `reports.case.status_changed` (the reporter's N10; the sender gets none). The
    file keeps its decision and becomes `replied`; a later report opens a new file (A24). One
    audit entry per reply and one for the file, last; commit. One clock reading.
    """

    def __init__(
        self,
        files: InvitationFileRepository,
        cases: AdminCaseRepository,
        actions: ModerationActionRepository,
        decisions: AutomatedDecisionRepository,
        templates: ReplyTemplateRepository,
        invitations: InvitationAdminReader,
        events: EventReader,
        people: PersonReader,
        accounts: AccountReader,
        outbox: EventOutbox,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._files = files
        self._cases = cases
        self._actions = actions
        self._decisions = decisions
        self._templates = templates
        self._invitations = invitations
        self._events = events
        self._people = people
        self._accounts = accounts
        self._outbox = outbox
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, group_id: UUID, command: ResolveInvitationFileCommand
    ) -> InvitationFileDto:
        now = self._clock()
        try:
            if await self._files.get_file(group_id) is None:
                raise AdminReportFileNotFoundError
            await self._cases.open_member_case_ids(group_id)
            file = open_file(await self._files.lock_file(group_id))
            member_ids = await self._cases.open_member_case_ids(group_id)
            automatic_id = await self._automatic_cooldown(file, command.decision, now)
            measure = plan_file_measure(
                decision=command.decision,
                rule_code=command.rule_code,
                reason=command.reason,
                cooldown_days=command.cooldown_days,
                has_automatic_cooldown=automatic_id is not None,
            )
            outcome = file_reply_outcome(command.decision)
            template = await self._templates.get_active(command.template_id)
            if template is None:
                raise AdminReportTemplateNotFoundError
            check_template(template, ReplyTemplatePurpose.INVITATION_FILE, outcome.value)
            action_id = await self._apply_measure(principal, file, measure, command, now)
            members = await self._awaiting_reply(member_ids)
            languages = await self._languages(members)
            until = appeal_until(now)
            for member in members:
                await self._reply(
                    member, template, outcome, languages, principal.user_id, until, now
                )
            await self._files.mark_replied(file.id, command.decision, now)
            await self._audit_replies(principal, members, command, outcome)
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="reports.invitation_file.resolve",
                module="reports",
                object_type="report_case_group",
                object_id=file.id,
                rule_code=command.rule_code,
                reason=command.reason,
                details={
                    "decision": command.decision.value,
                    "sender_user_id": str(file.sender_user_id),
                    "cooldown_days": measure.duration_days,
                    "moderation_action_id": _text(action_id),
                    "confirmed_automated_decision_id": (
                        _text(automatic_id) if measure.action_type is None else None
                    ),
                    "template_id": str(command.template_id),
                    "replied_case_ids": [str(member.id) for member in members],
                },
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return await build_invitation_file(
            group_id,
            files=self._files,
            invitations=self._invitations,
            events=self._events,
            people=self._people,
            accounts=self._accounts,
            now=now,
        )

    async def _automatic_cooldown(
        self, file: InvitationFileState, decision: GroupDecision, now: datetime
    ) -> UUID | None:
        """The automatic cooldown in effect now, locked so a lift or the expiry job cannot end
        it while it is confirmed."""
        if decision is not GroupDecision.INVITATION_COOLDOWN:
            return None
        active = await self._decisions.get_active(
            file.sender_user_id, AutomatedDecisionType.INVITATION_COOLDOWN.value
        )
        if active is None:
            return None
        locked = await self._decisions.lock(active.id)
        if locked is None or not is_cooldown_in_effect(locked.status, locked.ends_at, now):
            return None
        return locked.id

    async def _apply_measure(
        self,
        principal: StaffPrincipal,
        file: InvitationFileState,
        measure: FileMeasure,
        command: ResolveInvitationFileCommand,
        now: datetime,
    ) -> UUID | None:
        if measure.action_type is None:
            return None
        created = await create_moderation_action(
            CreateActionCommand(
                action_type=measure.action_type,
                actor_kind=ActorKind.STAFF,
                target_type=TargetType.USER,
                target_id=file.sender_user_id,
                subject_user_id=file.sender_user_id,
                group_id=file.id,
                actor_staff_id=principal.user_id,
                restriction_kind=measure.restriction_kind,
                duration_days=measure.duration_days,
                rule_code=command.rule_code,
                reason=command.reason,
            ),
            actions=self._actions,
            outbox=self._outbox,
            now=now,
        )
        return created.action.id

    async def _awaiting_reply(self, member_ids: Sequence[UUID]) -> list[AdminCaseState]:
        members: list[AdminCaseState] = []
        for member_id in member_ids:
            member = await self._cases.lock_case(member_id)
            if member is not None and is_replyable(member.kind, member.status):
                members.append(member)
        return members

    async def _languages(self, members: list[AdminCaseState]) -> Mapping[UUID, str]:
        reporter_ids = {member.reporter_user_id for member in members if member.reporter_user_id}
        return await self._accounts.get_languages(reporter_ids) if reporter_ids else {}

    async def _reply(
        self,
        member: AdminCaseState,
        template: ReplyTemplateRecord,
        outcome: CaseOutcome,
        languages: Mapping[UUID, str],
        staff_id: UUID,
        until: datetime,
        now: datetime,
    ) -> None:
        language = (
            languages.get(member.reporter_user_id, DEFAULT_REPLY_LANGUAGE)
            if member.reporter_user_id is not None
            else DEFAULT_REPLY_LANGUAGE
        )
        await self._cases.apply_reply(
            member.id,
            outcome=outcome,
            reply_text=file_reply_text(template, language, member.case_number),
            template_id=template.id,
            is_bad_faith=False,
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
                    outcome=outcome,
                    appeal_outcome=None,
                    appeal_until=until,
                    notify_subject_user_id=member.reporter_user_id,
                    occurred_at=now,
                )
            )
        )

    async def _audit_replies(
        self,
        principal: StaffPrincipal,
        members: list[AdminCaseState],
        command: ResolveInvitationFileCommand,
        outcome: CaseOutcome,
    ) -> None:
        """Each reply is logged separately (S9 step 3)."""
        for member in members:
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
                    "outcome": outcome.value,
                    "template_id": str(command.template_id),
                    "is_bad_faith": False,
                    "group_id": None if member.group_id is None else str(member.group_id),
                    "invitation_file_decision": command.decision.value,
                },
            )


def _text(value: UUID | None) -> str | None:
    return None if value is None else str(value)
