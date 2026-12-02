from dataclasses import replace
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.events.jobs import JobRequest
from app.common.events.outbox import EventOutbox
from app.modules.users.application.dto import AdminLegalHoldDto
from app.modules.users.application.mappers.admin_legal_hold_mapper import admin_legal_hold
from app.modules.users.domain.exceptions import (
    AdminLegalHoldAlreadyReleasedError,
    AdminLegalHoldNotFoundError,
)
from app.modules.users.domain.interfaces.repositories import (
    AdminUserRepository,
    LegalHoldRepository,
    UnitOfWork,
)
from app.modules.users.domain.rules.legal_holds import (
    RELEASE_HELD_SCOPES_JOB_NAME,
    release_queueing_lock,
)


class ReleaseLegalHoldUseCase:
    """`admin_users_release_legal_hold` (users.admin.yaml; BRQ-13 A11, R6).

    Roles: super_admin, admin, moderator. Lock order: the hold row. A hold the user does not
    have is `ADMIN_LEGAL_HOLD_NOT_FOUND`; one that is released is
    `ADMIN_LEGAL_HOLD_ALREADY_RELEASED`. The table has no release-reason column, so the reason
    lives in the audit entry. The release writes a job request for `users.release_held_scopes`
    through the outbox in the same transaction: a `partially_held` deletion then emits
    `users.legal_hold.released` for the scope. A running deletion that is not erased yet needs no
    job: the erasure reads only the active holds.
    """

    def __init__(
        self,
        holds: LegalHoldRepository,
        users: AdminUserRepository,
        outbox: EventOutbox,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._holds = holds
        self._users = users
        self._outbox = outbox
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, user_id: UUID, hold_id: UUID, reason: str
    ) -> AdminLegalHoldDto:
        now = self._clock()
        try:
            record = await self._holds.lock_legal_hold(user_id, hold_id)
            if record is None:
                raise AdminLegalHoldNotFoundError()
            if record.released_at is not None:
                raise AdminLegalHoldAlreadyReleasedError()
            await self._holds.release_legal_hold(hold_id, principal.user_id, now)
            await self._outbox.request_job(
                JobRequest(
                    job_name=RELEASE_HELD_SCOPES_JOB_NAME,
                    queueing_lock=release_queueing_lock(hold_id),
                )
            )
            released = replace(record, released_at=now, released_by=principal.user_id)
            staff = await self._users.get_staff_refs({record.placed_by, principal.user_id})
            hold = admin_legal_hold(released, staff)
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="users.legal_hold.released",
                module="users",
                object_type="user",
                object_id=user_id,
                case_id=record.case_id,
                reason=reason,
                details={"hold_id": str(hold_id)},
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return hold
