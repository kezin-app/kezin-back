from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.admin.audit import AdminAuditContext, audit_write
from app.common.authorization.entities import StaffPrincipal
from app.common.clock import Clock, utc_now
from app.common.events.outbox import EventOutbox
from app.modules.users.application.dto import AdminCommercialBadgeDto
from app.modules.users.domain.entities import CommercialChange
from app.modules.users.domain.enums import CommercialSetBy, UserRole
from app.modules.users.domain.events import user_commercial_changed_event
from app.modules.users.domain.exceptions import UserNotFoundError
from app.modules.users.domain.interfaces.repositories import AccountRepository, UnitOfWork
from app.modules.users.domain.rules.commercial_badge import (
    ModeratorBadgeChange,
    moderator_badge_change,
)


class SetCommercialBadgeUseCase:
    """`admin_users_set_commercial_badge` (users.admin.yaml; BRQ-02 S7, A11; BRQ-13 R6).

    Roles: super_admin, admin, moderator. Lock order: the users row. Only an app account with a
    profile has a badge (`USER_NOT_FOUND` otherwise). Setting writes `is_commercial` with
    `commercial_set_by = moderator` and the time; clearing writes `is_commercial = false` and no
    setter. A request that leaves the badge as it is writes, emits and audits nothing. A change
    emits `users.user.commercial_changed` (`set_by = moderator`) and is audited with the reason,
    last, in the same transaction.
    """

    def __init__(
        self,
        accounts: AccountRepository,
        outbox: EventOutbox,
        audit: AdminAuditContext,
        session: AsyncSession,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._accounts = accounts
        self._outbox = outbox
        self._audit = audit
        self._session = session
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(
        self, principal: StaffPrincipal, user_id: UUID, is_commercial: bool, reason: str
    ) -> AdminCommercialBadgeDto:
        now = self._clock()
        try:
            profile = await self._accounts.lock_profile(user_id)
            if profile is None or profile.role is not UserRole.USER or profile.display_name is None:
                raise UserNotFoundError()
            change = moderator_badge_change(
                profile.is_commercial, profile.commercial_set_by, is_commercial
            )
            if change is None:
                await self._unit_of_work.rollback()
                return AdminCommercialBadgeDto(
                    user_id,
                    profile.is_commercial,
                    profile.commercial_set_by,
                    profile.commercial_set_at,
                )
            if change is ModeratorBadgeChange.SET:
                await self._accounts.update_commercial(
                    user_id,
                    CommercialChange(
                        is_commercial=True, set_by=CommercialSetBy.MODERATOR, set_at=now
                    ),
                    now,
                )
                stored = AdminCommercialBadgeDto(user_id, True, CommercialSetBy.MODERATOR, now)
            else:
                await self._accounts.clear_commercial(user_id, now)
                stored = AdminCommercialBadgeDto(user_id, False, None, None)
            await self._outbox.emit(
                user_commercial_changed_event(
                    user_id,
                    CommercialChange(
                        is_commercial=is_commercial, set_by=CommercialSetBy.MODERATOR, set_at=now
                    ),
                )
            )
            await audit_write(
                self._audit,
                self._session,
                principal,
                action="users.commercial_badge.set",
                module="users",
                object_type="user",
                object_id=user_id,
                reason=reason,
                details={"is_commercial": is_commercial},
            )
            await self._unit_of_work.commit()
        except BaseException:
            await self._unit_of_work.rollback()
            raise
        return stored
