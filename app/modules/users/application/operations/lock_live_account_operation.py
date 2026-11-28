"""The guard every moderation and age-check subscriber starts with (users.md §6.1 `deleted`:
consumers drop events that would act on an erased user)."""

from uuid import UUID

from app.common.contracts.accounts import AccountReader
from app.modules.users.domain.entities import LockedAccount
from app.modules.users.domain.interfaces.repositories import AccountHoldRepository


async def lock_live_account(
    holds: AccountHoldRepository, accounts: AccountReader, user_id: UUID
) -> LockedAccount | None:
    """Locks the users row and returns it; `None` for a missing row and for an erased one
    (`AccountReader.filter_erased`). The caller's later hold writes find the row locked."""
    account = (await holds.lock_accounts([user_id])).get(user_id)
    if account is None or user_id in await accounts.filter_erased([user_id]):
        return None
    return account
