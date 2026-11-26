from app.common.after_commit import write_authorization_version
from app.common.authorization.repositories import AccessStateStore
from app.common.clock import Clock, utc_now
from app.modules.users.application.dto import UserDto
from app.modules.users.domain.enums import UserRole
from app.modules.users.domain.exceptions import UserNotFoundError
from app.modules.users.domain.interfaces.repositories import UnitOfWork, UserRepository


class BootstrapSuperAdminUseCase:
    """Creates or promotes the `SUPER_ADMIN_EMAIL` account (deploy command).

    A promotion bumps `authorization_version`; the new version is written to Redis only after
    the commit (retro X6), and a failed write is logged at WARNING.
    """

    def __init__(
        self,
        user_repository: UserRepository,
        access_state_store: AccessStateStore,
        unit_of_work: UnitOfWork,
        *,
        clock: Clock = utc_now,
    ) -> None:
        self._users = user_repository
        self._access_state = access_state_store
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, email: str) -> UserDto:
        normalized_email = email.strip().lower()
        user = await self._users.get_or_create(
            normalized_email, self._clock(), UserRole.SUPER_ADMIN
        )
        if user.role == UserRole.SUPER_ADMIN:
            await self._unit_of_work.commit()
            return UserDto.from_entity(user)

        try:
            updated = await self._users.update_role(user.id, UserRole.SUPER_ADMIN)
            if updated is None:
                raise UserNotFoundError()
            await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise
        await write_authorization_version(
            self._access_state, updated.id, updated.authorization_version
        )
        return UserDto.from_entity(updated)
