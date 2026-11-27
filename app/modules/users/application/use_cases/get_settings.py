from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.users.application.operations.sync_effective_language_operation import (
    sync_effective_language,
)
from app.modules.users.domain.entities import AccountSettings
from app.modules.users.domain.exceptions import AppAccountMissingError
from app.modules.users.domain.interfaces.repositories import AccountRepository, UnitOfWork


class GetSettingsUseCase:
    """`users_get_settings` (users.yaml; BRQ-02 S4.1–S4.2, R11; BRQ-14 S1.1–S1.3, AC1–AC3).

    Syncs the effective language first (D-11) and commits only when it wrote.
    """

    def __init__(
        self,
        accounts: AccountRepository,
        unit_of_work: UnitOfWork,
        clock: Clock = utc_now,
    ) -> None:
        self._accounts = accounts
        self._unit_of_work = unit_of_work
        self._clock = clock

    async def execute(self, user_id: UUID, request_language: str) -> AccountSettings:
        account = await self._accounts.get_account(user_id)
        if account is None or account.display_name is None:
            raise AppAccountMissingError()
        settings = await sync_effective_language(
            self._accounts,
            user_id=user_id,
            settings=account.settings,
            request_language=request_language,
            now=self._clock(),
        )
        if settings is not account.settings:
            try:
                await self._unit_of_work.commit()
            except Exception:
                await self._unit_of_work.rollback()
                raise
        return settings
