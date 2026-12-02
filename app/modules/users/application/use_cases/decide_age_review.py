from dataclasses import replace
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.modules.users.application.dto import AdminAgeReviewDto
from app.modules.users.application.mappers.admin_age_review_mapper import admin_age_review
from app.modules.users.domain.entities import AgeReviewDecision
from app.modules.users.domain.enums import AgeReviewStatus
from app.modules.users.domain.exceptions import (
    AdminAgeReviewAlreadyDecidedError,
    AdminAgeReviewNotFoundError,
)
from app.modules.users.domain.interfaces.repositories import (
    AdminAgeReviewRepository,
    AdminUserRepository,
    UnitOfWork,
)


class DecideAgeReviewUseCase:
    """`admin_users_decide_age_review` (users.admin.yaml; BRQ-01 A14, AC10, R10; BRQ-13 R6;
    Decision Q-USERS-1).

    Roles: super_admin, admin, moderator. Lock order: the review row. A review that is not
    `open` is `ADMIN_AGE_REVIEW_ALREADY_DECIDED`. `refused` changes only the review (the 30-day
    flag stays). `allowed` also ends the flag by setting its `flagged_until` to now, so the
    person may register again; no account is created. The review keeps its decision and dates
    until the 30-day purge. The action is audited with the note, last, in the same transaction.
    """

    def __init__(
        self,
        reviews: AdminAgeReviewRepository,
        users: AdminUserRepository,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._reviews = reviews
        self._users = users
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self,
        principal: StaffPrincipal,
        review_id: UUID,
        decision: AgeReviewStatus,
        note: str,
    ) -> AdminAgeReviewDto:
        now = self._clock()
        try:
            record = await self._reviews.lock_age_review(review_id)
            if record is None:
                raise AdminAgeReviewNotFoundError()
            if record.status is not AgeReviewStatus.OPEN:
                raise AdminAgeReviewAlreadyDecidedError()
            await self._reviews.decide_age_review(
                review_id,
                AgeReviewDecision(
                    status=decision, decided_at=now, decided_by=principal.user_id, note=note
                ),
            )
            if decision is AgeReviewStatus.ALLOWED:
                await self._reviews.end_flag(record.flag_id, now)
            staff = await self._users.get_staff_refs([principal.user_id])
            decided = replace(
                record,
                status=decision,
                decided_at=now,
                decided_by=principal.user_id,
                decision_note=note,
                flagged_until=now if decision is AgeReviewStatus.ALLOWED else record.flagged_until,
            )
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="users.age_review.decided",
                module="users",
                object_type="age_review",
                object_id=review_id,
                reason=note,
                details={"decision": decision.value},
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return admin_age_review(decided, staff)
