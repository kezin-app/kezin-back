import logging
from dataclasses import replace
from datetime import date, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_access, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.common.contracts.sessions import SessionService
from app.common.contracts.working_days import WorkingDayCalendarReader
from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.modules.users.application.dto import AdminDataSubjectRequestDto
from app.modules.users.application.mappers.admin_data_subject_request_mapper import (
    admin_data_subject_request,
)
from app.modules.users.application.operations.apply_account_hold_operation import (
    apply_account_hold,
)
from app.modules.users.application.operations.open_account_deletion_operation import (
    open_account_deletion,
)
from app.modules.users.domain.entities import (
    DataSubjectRequest,
    NewAccountHold,
    NewDataExport,
)
from app.modules.users.domain.enums import (
    AccountHoldKind,
    AccountHoldSource,
    DataExportSource,
    DataSubjectRequestKind,
    DataSubjectRequestStatus,
    DeletionEventReason,
    DeletionReason,
    DeletionSource,
    StatusChangeCause,
    UserStatus,
)
from app.modules.users.domain.events import export_requested_event
from app.modules.users.domain.exceptions import (
    AccountDeletionHoldNotAppliedError,
    AdminDsrNotFoundError,
    AppAccountMissingError,
    DeletionAlreadyRequestedError,
)
from app.modules.users.domain.interfaces.repositories import (
    AccountDeletionRepository,
    AccountHoldRepository,
    AdminUserRepository,
    ConsentRepository,
    DataExportRepository,
    DataSubjectRequestRepository,
    UnitOfWork,
)
from app.modules.users.domain.rules.age import almaty_date
from app.modules.users.domain.rules.data_export import (
    BUILD_DATA_EXPORT_JOB_NAME,
    FIRST_BUILD_LOCK_VERSION,
    STAFF_EXPORT_DUE_WORKING_DAYS,
    build_queueing_lock,
)
from app.modules.users.domain.rules.data_subject_requests import ensure_executable
from app.modules.users.domain.rules.deletion_hold import deletion_hold_took_effect
from app.modules.users.domain.rules.deletion_preview import ERASURE_WORKING_DAYS

logger = logging.getLogger(__name__)


class ExecuteDataSubjectRequestUseCase:
    """`admin_users_execute_data_subject_request` (users.admin.yaml; BRQ-13 S3 step 3, R7, R8,
    A11, A12, AC9, 4.6).

    Roles: super_admin, admin. Lock order: the request row, then the users row (inside the
    deletion starter) or the user's export rows. Only a verified request is executed
    (`ADMIN_DSR_NOT_VERIFIED` while it waits for its code, `ADMIN_DSR_INVALID_STATE` when it is
    rejected or executed). The access to the person's data is logged first (kind `data_export` or
    `deletion`, in its own committed unit, R7); then, in one transaction and one clock read:

    - export: a `preparing` row (source `staff`, the executing member, `verified_at` of the
      request, due 10 working days from now), the `users.build_data_export` job request and
      `users.export.requested`;
    - deletion: the same starter operations as the user's own request (`open_account_deletion`,
      then the `deletion` hold last): source `staff`, reason `data_subject_request`, due 15
      working days from now, hold source `staff`, every session revoked, C5 withdrawn; an
      existing deletion is `DELETION_ALREADY_REQUESTED`. The C5 and F2 preconditions of the
      epic-3 retro (withdraw C5 on every deletion path, expire the exports on erasure) are in
      those operations and in the erasure job already.

    The request becomes `executed` with the row it started, and the action is audited, last.
    """

    def __init__(
        self,
        holds: AccountHoldRepository,
        deletions: AccountDeletionRepository,
        consents: ConsentRepository,
        exports: DataExportRepository,
        requests: DataSubjectRequestRepository,
        users: AdminUserRepository,
        working_days: WorkingDayCalendarReader,
        outbox: EventOutbox,
        sessions: SessionService,
        access_state: AccessStateStore,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._holds = holds
        self._deletions = deletions
        self._consents = consents
        self._exports = exports
        self._requests = requests
        self._users = users
        self._working_days = working_days
        self._outbox = outbox
        self._sessions = sessions
        self._access_state = access_state
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, user_id: UUID, request_id: UUID
    ) -> AdminDataSubjectRequestDto:
        now = self._clock()
        try:
            request = await self._requests.lock_request(user_id, request_id)
            if request is None:
                raise AdminDsrNotFoundError()
            ensure_executable(request)
            await audit_access(
                self._audit,
                principal,
                access_kind=(
                    "data_export" if request.kind is DataSubjectRequestKind.EXPORT else "deletion"
                ),
                object_type="user",
                object_id=user_id,
                reason=request.note,
                details={"request_id": str(request_id)},
            )
            if request.kind is DataSubjectRequestKind.EXPORT:
                export_id, deletion_id, due_on = await self._start_export(principal, request, now)
            else:
                export_id, deletion_id, due_on = await self._start_deletion(principal, request, now)
            await self._requests.mark_executed(
                request_id, executed_at=now, export_id=export_id, deletion_id=deletion_id
            )
            staff = await self._users.get_staff_refs([request.created_by])
            executed = admin_data_subject_request(
                replace(
                    request,
                    status=DataSubjectRequestStatus.EXECUTED,
                    executed_at=now,
                    export_id=export_id,
                    deletion_id=deletion_id,
                    due_on=due_on,
                ),
                staff,
            )
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="users.data_subject_request.executed",
                module="users",
                object_type="user",
                object_id=user_id,
                details={"request_id": str(request_id), "kind": request.kind.value},
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return executed

    async def _start_export(
        self, principal: StaffPrincipal, request: DataSubjectRequest, now: datetime
    ) -> tuple[UUID | None, UUID | None, date]:
        await self._exports.lock_user_exports(request.user_id)
        due_on = almaty_date(
            await self._working_days.add_working_days(now, STAFF_EXPORT_DUE_WORKING_DAYS)
        )
        export = await self._exports.insert(
            request.user_id,
            NewDataExport(
                source=DataExportSource.STAFF,
                requested_at=now,
                due_on=due_on,
                actor_id=principal.user_id,
                verified_at=request.verified_at,
            ),
        )
        await self._outbox.request_job(
            JobRequest(
                job_name=BUILD_DATA_EXPORT_JOB_NAME,
                args={"export_id": export.id},
                queueing_lock=build_queueing_lock(export.id, FIRST_BUILD_LOCK_VERSION),
            )
        )
        await self._outbox.emit(export_requested_event(export))
        return export.id, None, due_on

    async def _start_deletion(
        self, principal: StaffPrincipal, request: DataSubjectRequest, now: datetime
    ) -> tuple[UUID | None, UUID | None, date]:
        due_on = almaty_date(await self._working_days.add_working_days(now, ERASURE_WORKING_DAYS))
        user_id = request.user_id
        account = (await self._holds.lock_accounts([user_id])).get(user_id)
        if account is None:
            raise AppAccountMissingError()
        if account.derived.status in (UserStatus.DELETION_REQUESTED, UserStatus.DELETED):
            raise DeletionAlreadyRequestedError()
        deletion = await open_account_deletion(
            self._deletions,
            self._consents,
            self._outbox,
            user_id=user_id,
            source=DeletionSource.STAFF,
            reason=DeletionReason.DATA_SUBJECT_REQUEST,
            event_reason=DeletionEventReason.STAFF,
            due_on=due_on,
            now=now,
            actor_id=principal.user_id,
            verified_at=request.verified_at,
        )
        # Last: it revokes the sessions, and their Redis tombstones outlive a rollback.
        change = await apply_account_hold(
            self._holds,
            self._outbox,
            self._sessions,
            self._access_state,
            self._session,
            user_id=user_id,
            add=NewAccountHold(
                kind=AccountHoldKind.DELETION,
                source=AccountHoldSource.STAFF,
                source_ref=deletion.id,
                starts_at=now,
            ),
            cause=StatusChangeCause.DELETION_REQUESTED,
            now=now,
        )
        if not deletion_hold_took_effect(change):
            logger.error("account_deletion_hold_not_applied user_id=%s", user_id)
            raise AccountDeletionHoldNotAppliedError()
        return None, deletion.id, due_on
