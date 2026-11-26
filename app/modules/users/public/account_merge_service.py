"""INTERIM (epic 2): users `AccountMergeService` over the template `users` table (auth-design.md,
user decision 2026-11-25). The users epic replaces it with the service that adds the hold
`merge` and emits `users.user.merged` (Q-E2-3)."""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.contracts.account_merge import AccountMergeNotAllowed
from app.modules.users.domain.enums import UserStatus
from app.modules.users.domain.interfaces.repositories import UserRepository


class InterimAccountMergeService:
    """INTERIM (epic 2): `AccountMergeService` over the template `users` table.

    Writing port: works in the caller's session and never commits. Locks both users rows in
    ascending id order (`_ports.md` lock order), refuses with `AccountMergeNotAllowed` when the
    ids are equal, a row is missing or the provisional account is not `active`, then sets the
    provisional user's status to `deleted` and bumps its `authorization_version`. It emits no
    `users.user.merged`: the users epic replaces it with the service that adds the hold `merge`
    and emits the events (Q-E2-3).
    """

    def __init__(self, repository_for: Callable[[AsyncSession], UserRepository]) -> None:
        self._repository_for = repository_for

    async def close_provisional_account(
        self, session: AsyncSession, user_id: UUID, merged_into_user_id: UUID
    ) -> None:
        if user_id == merged_into_user_id:
            raise AccountMergeNotAllowed()
        repository = self._repository_for(session)
        statuses = await repository.lock_statuses([user_id, merged_into_user_id])
        if merged_into_user_id not in statuses or statuses.get(user_id) != UserStatus.ACTIVE:
            raise AccountMergeNotAllowed()
        await repository.update_status(user_id, UserStatus.DELETED)
