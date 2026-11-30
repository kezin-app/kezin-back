from uuid import UUID

from app.common.contracts.staff_credentials import StaffCredentialsNotFound
from app.modules.auth.domain.interfaces.repositories import AuthRepository


class EnableStaffAccountUseCase:
    """`StaffCredentialService.enable`: works in the caller's transaction and never commits.

    Clears `disabled_at`; an account that is not disabled is left as it is. The password, the
    lock and the setup link are not touched: an enabled member signs in with the password already
    set, or with the pending link. Raises `StaffCredentialsNotFound` without credentials. Lock
    order: the users row (caller), then the credentials row.
    """

    def __init__(self, auth_repository: AuthRepository) -> None:
        self._auth = auth_repository

    async def execute(self, user_id: UUID) -> None:
        credentials = await self._auth.lock_staff_credentials(user_id)
        if credentials is None:
            raise StaffCredentialsNotFound()
        if credentials.disabled_at is not None:
            await self._auth.set_staff_disabled_at(user_id, None)
