from app.common.clock import Clock, utc_now
from app.modules.auth.domain.interfaces.repositories import AuthRepository


class ExpireStaffSetupTokensUseCase:
    """Job `auth.expire_staff_setup_tokens` (auth.md §7): clear the setup token hash and expiry of
    every staff row whose link expired. The account then shows `invited` without a usable link
    until a new one is issued. Safe to run again: a cleared row no longer matches. Returns the
    number of cleared links."""

    def __init__(self, auth_repository: AuthRepository, *, clock: Clock = utc_now) -> None:
        self._auth = auth_repository
        self._clock = clock

    async def execute(self) -> int:
        return await self._auth.clear_expired_setup_tokens(self._clock())
