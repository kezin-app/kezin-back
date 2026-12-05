from uuid import UUID

from app.common.admin.audit import AdminAuditContext, audit_access
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.contracts.accounts import AccountReader
from app.common.contracts.event_facts import EventReader
from app.common.contracts.invitation_files import InvitationAdminReader
from app.common.contracts.people import PersonReader
from app.modules.reports.application.dto import InvitationFileDto
from app.modules.reports.application.operations.build_invitation_file_operation import (
    build_invitation_file,
)
from app.modules.reports.domain.interfaces.repositories import InvitationFileRepository


class GetInvitationFileUseCase:
    """`admin_reports_get_invitation_file` (reports.admin.yaml; BRQ-13 S9 step 2, R15, AC20, 4.7
    invitationReportFile).

    Roles: super_admin, admin, moderator, support (read-only). The access entry
    (`invitation_file_view`) is written first in its own committed unit of work, so it exists
    when the read then fails (ADMIN_REPORT_FILE_NOT_FOUND). Reads only; one clock reading.
    """

    def __init__(
        self,
        files: InvitationFileRepository,
        invitations: InvitationAdminReader,
        events: EventReader,
        people: PersonReader,
        accounts: AccountReader,
        audit: AdminAuditContext,
        clock: Clock = utc_now,
    ) -> None:
        self._files = files
        self._invitations = invitations
        self._events = events
        self._people = people
        self._accounts = accounts
        self._audit = audit
        self._clock = clock

    async def execute(self, principal: StaffPrincipal, group_id: UUID) -> InvitationFileDto:
        await audit_access(
            self._audit,
            principal,
            access_kind="invitation_file_view",
            object_type="report_case_group",
            object_id=group_id,
            reason=None,
        )
        return await build_invitation_file(
            group_id,
            files=self._files,
            invitations=self._invitations,
            events=self._events,
            people=self._people,
            accounts=self._accounts,
            now=self._clock(),
        )
