from dataclasses import replace
from datetime import datetime
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.modules.users.application.dto import UpdateSettingsCommand
from app.modules.users.application.operations.sync_effective_language_operation import (
    sync_effective_language,
)
from app.modules.users.domain.entities import AccountSettings, SettingsChange
from app.modules.users.domain.exceptions import AppAccountMissingError
from app.modules.users.domain.interfaces.repositories import AccountRepository, UnitOfWork


class UpdateSettingsUseCase:
    """`users_update_settings` (users.yaml; BRQ-02 S4.1–S4.2, R11; BRQ-14 S1.2, AC2).

    Writes the interface language and the feed mode that differ from the stored ones, then
    syncs the effective language with the resulting interface language (D-11): a manual choice
    becomes the effective language, `system` takes the request's language. Commits only when
    something was written.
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

    async def execute(self, user_id: UUID, command: UpdateSettingsCommand) -> AccountSettings:
        account = await self._accounts.get_account(user_id)
        if account is None or account.display_name is None:
            raise AppAccountMissingError()
        now = self._clock()
        try:
            changed = await self._apply_change(user_id, account.settings, command, now)
            settings = await sync_effective_language(
                self._accounts,
                user_id=user_id,
                settings=changed,
                request_language=command.request_language,
                now=now,
            )
            if settings != account.settings:
                await self._unit_of_work.commit()
        except Exception:
            await self._unit_of_work.rollback()
            raise
        return settings

    async def _apply_change(
        self,
        user_id: UUID,
        current: AccountSettings,
        command: UpdateSettingsCommand,
        now: datetime,
    ) -> AccountSettings:
        change = SettingsChange(
            interface_language=(
                command.interface_language
                if command.interface_language not in (None, current.interface_language)
                else None
            ),
            feed_mode=(
                command.feed_mode if command.feed_mode not in (None, current.feed_mode) else None
            ),
        )
        if change == SettingsChange():
            return current
        await self._accounts.update_settings(user_id, change, now)
        return replace(
            current,
            interface_language=change.interface_language or current.interface_language,
            feed_mode=change.feed_mode or current.feed_mode,
        )
