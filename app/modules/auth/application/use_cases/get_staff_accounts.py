from collections.abc import Mapping, Sequence
from uuid import UUID

from app.common.clock import Clock, utc_now
from app.common.contracts.staff_credentials import StaffAccountState
from app.modules.auth.domain.interfaces.repositories import AuthRepository
from app.modules.auth.domain.rules.staff_credentials import staff_account_state


class GetStaffAccountsUseCase:
    """`StaffCredentialReader.get_staff_accounts`: the e-mail, the derived account state, the
    emergency flag and the last sign-in of each user that has staff credentials; a user without
    credentials is absent from the result. No password or token data leaves auth. The clock is
    read once."""

    def __init__(self, auth_repository: AuthRepository, *, clock: Clock = utc_now) -> None:
        self._auth = auth_repository
        self._clock = clock

    async def execute(self, user_ids: Sequence[UUID]) -> Mapping[UUID, StaffAccountState]:
        now = self._clock()
        return {
            credentials.user_id: StaffAccountState(
                email=credentials.email,
                account_state=staff_account_state(credentials, now),
                is_emergency=credentials.is_emergency,
                last_sign_in_at=credentials.last_sign_in_at,
            )
            for credentials in await self._auth.list_staff_credentials(user_ids)
        }
